/** 两个底座使用同一严格字段树；DSL由适配器投影到各自工具API。 */
const string = { type: 'string' };
const object = fields => ({ type: 'object', additionalProperties: false,
  properties: Object.fromEntries(Object.entries(fields).map(([key, value]) => [key, { ...value, required: true }])) });
const array = items => ({ type: 'array', items });
const choice = values => ({ type: 'string', enum: values });
const ref = { oneOf: [object({ event_id: string, span_id: string }),object({ event_id: string, quote: string }), object({ event_id: string,
  observation: choice(['empty_content', 'truncated', 'occurrence']) })] };
const refs = array(ref);
const limitations = array(string);
const process = object({ id:string,evidence_stage:choice(['current_instruction','provided_material','explicit_choice','test_design',
  'feedback_response','result_decision','future_requirement','unresolved','agent_execution','background']),
  subject: choice(['person_instruction', 'submitted_material', 'assistant_claim',
  'tool_feedback', 'background', 'unknown']), text: string, refs });
const responsibility = { oneOf: [{ type: 'null' }, object({ knowable: string, controllable: string,
  alternative: string, impact: string, refs })] };

module.exports = object({ version: { type: 'string', const: 'zhiyongli-process-analysis-20261127.4' },
  case_id: string,
  input_attributions: array(object({ event_id: string,
    kind: choice(['person_instruction', 'provided_material', 'agent_control', 'mixed', 'uncertain']), reason: string, refs })),
  tasks: array(object({ id: string, title: string, goal: string, goal_state: choice(['observed', 'inferred', 'unresolved']),
    goal_refs: refs, process: array(process), outcome: string, outcome_refs: refs, limitations })),
  judgments: array(object({ id: string, task_id: string, item_code: choice(['P1','P2','P3','M1','M2','M3','J1','J2','J3','E1','E2','E3']),
    need: string, behavior: string, reason: string, effect: choice(['support','shortfall','unresolved']),
    support: refs, counter: refs, responsibility, limitations })), limitations });
