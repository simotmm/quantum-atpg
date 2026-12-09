
use std::collections::{HashSet, VecDeque};

use serde_json::{Value, json};

use crate::dag::Dag;
use crate::netlist::{Gate, GateType, Netlist};
use crate::parser::file_iscas89_atlanta_to_netlist;
use crate::pattern_generator::InputPattern;
use crate::ppsfp::{Fault, PPSFPSimulator};

const MAX_EXACT_INPUTS: usize = 20;

pub fn export_miter_json(
    path: &str,
    fault_index: usize,
    enumerate_solutions: bool,
) -> Result<String, String> {
    let netlist = file_iscas89_atlanta_to_netlist(path);
    let dag = Dag::from_netlist(&netlist);
    let faults = dag.generate_fault_list(None, None);

    // Numero totale di fault generati da Rust.
    let total_faults = faults.len();

    let fault = faults.get(fault_index).ok_or_else(|| {
        format!(
            "Fault index {fault_index} is out of range; the Rust fault list contains {} entries.",
            total_faults
        )
    })?;

    export_miter_for_fault(
        &netlist,
        fault,
        fault_index,
        total_faults,
        enumerate_solutions,
    )
}

fn export_miter_for_fault(
    netlist: &Netlist,
    fault: &Fault,
    fault_index: usize,
    total_faults: usize,
    enumerate_solutions: bool,
) -> Result<String, String> {
    let (working_netlist, simulation_fault) =
        prepare_fault_model(netlist, fault, fault_index)?;

    let good_dag = Dag::from_netlist(&working_netlist);

    let fault_node = good_dag
        .nodes
        .iter()
        .position(|node| node.outputs.first() == Some(&simulation_fault.wire))
        .ok_or_else(|| {
            format!(
                "Fault wire {:?} is not a gate output.",
                simulation_fault.wire
            )
        })?;

    let mut faulty_dag = good_dag.clone();

    if !faulty_dag.inject_fault(simulation_fault.clone()) {
        return Err(format!(
            "Rust fault injection failed for {:?}.",
            simulation_fault.wire
        ));
    }

    let mut output_ids = Vec::new();
    let mut good_outputs = Vec::new();
    let mut faulty_outputs = Vec::new();

    for output in &working_netlist.outputs {
        if let Some(id) = good_dag
            .nodes
            .iter()
            .position(|node| node.is_final && node.outputs.first() == Some(output))
        {
            if faulty_dag.affected.contains(&id) {
                output_ids.push(id);
                good_outputs.push(output.clone());

                faulty_outputs.push(
                    faulty_dag.nodes[id]
                        .outputs
                        .first()
                        .ok_or_else(|| {
                            format!("Output node {id} has no output wire.")
                        })?
                        .clone(),
                );
            }
        }
    }

    if output_ids.is_empty() {
        return Err(format!(
            "Fault {:?} does not reach a primary output.",
            fault.wire
        ));
    }

    let cone = upstream_cone(&good_dag, &output_ids);
    let order = topological_order(&good_dag, &cone)?;

    let primary_inputs: HashSet<&str> =
        working_netlist.inputs.iter().map(String::as_str).collect();

    let used_inputs: HashSet<&str> = cone
        .iter()
        .flat_map(|&id| {
            good_dag.nodes[id]
                .inputs
                .iter()
                .map(String::as_str)
        })
        .filter(|input| primary_inputs.contains(input))
        .collect();

    let search_inputs: Vec<String> = working_netlist
        .inputs
        .iter()
        .filter(|input| used_inputs.contains(input.as_str()))
        .cloned()
        .collect();

    if search_inputs.is_empty() {
        return Err(
            "The reduced miter has no primary input variables.".to_string()
        );
    }

    if enumerate_solutions && search_inputs.len() > MAX_EXACT_INPUTS {
        return Err(format!(
            "Exact solution export is limited to {MAX_EXACT_INPUTS} miter inputs; the reduced cone has {}.",
            search_inputs.len()
        ));
    }

    let good_gates = export_gates(&good_dag, &order, None)?;

    let faulty_gates =
        export_gates(&faulty_dag, &order, Some((fault_node, fault.sa1)))?;

    let solutions = enumerate_solutions.then(|| {
        find_detecting_assignments(
            &working_netlist,
            &good_dag,
            &simulation_fault,
            &search_inputs,
        )
    });

    let payload = json!({
        "format_version": 2,

        // Numero totale di fault presenti nella lista Rust.
        "total_faults": total_faults,

        "fault": {
            "index": fault_index,
            "wire": fault.wire,
            "stuck_at": if fault.sa1 { 1 } else { 0 },
            "site": fault.site,
        },

        "good": {
            "inputs": search_inputs,
            "gates": good_gates,
            "outputs": good_outputs,
        },

        "faulty": {
            "inputs": search_inputs,
            "gates": faulty_gates,
            "outputs": faulty_outputs,
        },

        "solution_assignments": solutions,
    });

    serde_json::to_string(&payload)
        .map_err(|error| error.to_string())
}

fn prepare_fault_model(
    netlist: &Netlist,
    fault: &Fault,
    fault_index: usize,
) -> Result<(Netlist, Fault), String> {
    let Some(site) = &fault.site else {
        return Ok((netlist.clone(), fault.clone()));
    };

    let (source, destination) = site.split_once("->").ok_or_else(|| {
        format!(
            "Invalid site descriptor {site:?}; expected source->destination."
        )
    })?;

    if source != fault.wire.as_str() {
        return Err(format!(
            "Site descriptor {site:?} does not match fault wire {:?}.",
            fault.wire
        ));
    }

    let mut adapted = netlist.clone();

    let consumer_index = adapted
        .gates
        .iter()
        .position(|gate| {
            gate.outputs.first().map(String::as_str) == Some(destination)
        })
        .ok_or_else(|| {
            format!(
                "Site destination {destination:?} is not a gate output."
            )
        })?;

    if !adapted.gates[consumer_index]
        .inputs
        .iter()
        .any(|input| input == source)
    {
        return Err(format!(
            "Site source {source:?} is not an input of gate {destination:?}."
        ));
    }

    let mut used_names: HashSet<String> = adapted
        .inputs
        .iter()
        .chain(&adapted.outputs)
        .chain(adapted.gates.iter().flat_map(|gate| gate.outputs.iter()))
        .chain(adapted.gates.iter().flat_map(|gate| gate.inputs.iter()))
        .cloned()
        .collect();

    let mut suffix = 0usize;

    let proxy = loop {
        let candidate = format!("__miter_site_{fault_index}_{suffix}");

        if used_names.insert(candidate.clone()) {
            break candidate;
        }

        suffix += 1;
    };

    for input in &mut adapted.gates[consumer_index].inputs {
        if input == source {
            *input = proxy.clone();
        }
    }

    adapted.gates.push(Gate {
        name: proxy.clone(),
        gate_type: GateType::BUF,
        outputs: vec![proxy.clone()],
        inputs: vec![source.to_string()],
    });

    Ok((
        adapted,
        Fault::new(proxy, fault.sa1),
    ))
}

fn upstream_cone(dag: &Dag, outputs: &[usize]) -> HashSet<usize> {
    let mut cone = HashSet::new();
    let mut stack = outputs.to_vec();

    while let Some(id) = stack.pop() {
        if cone.insert(id) {
            stack.extend(dag.rev_adj[id].iter().copied());
        }
    }

    cone
}

fn topological_order(
    dag: &Dag,
    cone: &HashSet<usize>,
) -> Result<Vec<usize>, String> {
    let mut indegree = vec![0usize; dag.nodes.len()];

    for &id in cone {
        indegree[id] = dag.rev_adj[id]
            .iter()
            .filter(|predecessor| cone.contains(predecessor))
            .count();
    }

    let mut ready: VecDeque<usize> = (0..dag.nodes.len())
        .filter(|id| cone.contains(id) && indegree[*id] == 0)
        .collect();

    let mut order = Vec::with_capacity(cone.len());

    while let Some(id) = ready.pop_front() {
        order.push(id);

        for &successor in &dag.succ_adj[id] {
            if cone.contains(&successor) {
                indegree[successor] -= 1;

                if indegree[successor] == 0 {
                    ready.push_back(successor);
                }
            }
        }
    }

    if order.len() != cone.len() {
        return Err("The selected miter cone is not a DAG.".to_string());
    }

    Ok(order)
}

fn export_gates(
    dag: &Dag,
    order: &[usize],
    forced_node: Option<(usize, bool)>,
) -> Result<Vec<Value>, String> {
    order
        .iter()
        .map(|&id| {
            let node = &dag.nodes[id];

            let output = node
                .outputs
                .first()
                .ok_or_else(|| {
                    format!("DAG node {id} has no output wire.")
                })?;

            let (op, inputs) = match forced_node {
                Some((fault_id, sa1)) if fault_id == id => (
                    if sa1 { "CONST1" } else { "CONST0" }.to_string(),
                    Vec::<String>::new(),
                ),

                _ => {
                    if node.gate_type == GateType::INVALID {
                        return Err(format!(
                            "Unsupported gate type at node {} ({output:?}).",
                            node.name
                        ));
                    }

                    (node.gate_type.to_string(), node.inputs.clone())
                }
            };

            Ok(json!({
                "op": op,
                "inputs": inputs,
                "output": output,
            }))
        })
        .collect()
}

fn find_detecting_assignments(
    netlist: &Netlist,
    good_dag: &Dag,
    fault: &Fault,
    search_inputs: &[String],
) -> Vec<String> {
    let mut simulator = PPSFPSimulator::new(good_dag);

    let mut pattern = InputPattern::from_strings(
        netlist.inputs.clone()
    );

    let n_assignments = 1usize << search_inputs.len();

    let mut solutions = Vec::new();

    for assignment in 0..n_assignments {
        for (bit, input) in search_inputs.iter().enumerate() {
            pattern.set(
                input,
                ((assignment >> bit) & 1) as u32,
            );
        }

        if simulator.simulate_single_input(&pattern, 0, fault) != 0 {
            solutions.push(
                (0..search_inputs.len())
                    .map(|bit| {
                        if (assignment >> bit) & 1 == 1 {
                            '1'
                        } else {
                            '0'
                        }
                    })
                    .collect(),
            );
        }
    }

    solutions
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::netlist::Gate;

    fn and_netlist() -> Netlist {
        Netlist {
            inputs: vec![
                "a".to_string(),
                "b".to_string(),
            ],
            outputs: vec!["y".to_string()],
            gates: vec![Gate {
                name: "y".to_string(),
                gate_type: GateType::AND,
                outputs: vec!["y".to_string()],
                inputs: vec![
                    "a".to_string(),
                    "b".to_string(),
                ],
            }],
        }
    }

    #[test]
    fn exports_cone_and_detecting_assignment_using_rust_simulator() {
        let payload = export_miter_for_fault(
            &and_netlist(),
            &Fault::new("y".to_string(), false),
            0,
            1,
            true,
        )
        .unwrap();

        let value: Value = serde_json::from_str(&payload).unwrap();

        assert_eq!(value["format_version"], 2);
        assert_eq!(value["total_faults"], 1);
        assert_eq!(value["good"]["inputs"], json!(["a", "b"]));
        assert_eq!(value["good"]["gates"][0]["op"], "AND");
        assert_eq!(value["faulty"]["gates"][0]["op"], "CONST0");
        assert_eq!(value["solution_assignments"], json!(["11"]));
    }

    #[test]
    fn exports_site_specific_faults_as_wire_proxies() {
        let fault = Fault::new_with_site(
            "a".to_string(),
            false,
            Some("a->y".to_string()),
        );

        let payload = export_miter_for_fault(
            &and_netlist(),
            &fault,
            0,
            1,
            true,
        )
        .unwrap();

        let value: Value = serde_json::from_str(&payload).unwrap();

        assert_eq!(value["total_faults"], 1);
        assert_eq!(value["fault"]["site"], "a->y");
        assert_eq!(value["solution_assignments"], json!(["11"]));
        assert_eq!(value["faulty"]["gates"][0]["op"], "CONST0");
        assert_eq!(value["faulty"]["gates"][1]["op"], "AND");
    }

    #[test]
    fn skips_solution_enumeration_when_disabled() {
        let payload = export_miter_for_fault(
            &and_netlist(),
            &Fault::new("y".to_string(), false),
            0,
            1,
            false,
        )
        .unwrap();

        let value: Value = serde_json::from_str(&payload).unwrap();
        assert_eq!(value["solution_assignments"], Value::Null);
        assert_eq!(value["good"]["inputs"], json!(["a", "b"]));
        assert_eq!(value["faulty"]["gates"][0]["op"], "CONST0");
    }
}
