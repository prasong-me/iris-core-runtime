"""Server-owned identities, stage contracts and routes; never caller-selected nodes."""
from dataclasses import dataclass
from pathlib import Path
from hashlib import sha256
from .contracts import sha
from ..errors import RuntimeGuardError

@dataclass(frozen=True)
class Node:
    node_id: str
    version: str
    input_event: str
    output_event: str
    mode: str

NODES = (
    Node('iris.intake','1.0.0','iris.intake.v1','iris.intake.ready','local'),
    Node('iris.source.read','1.0.0','iris.intake.ready','iris.source.ready','host_tool'),
    Node('iris.model.analyze','1.0.0','iris.source.ready','iris.model.result','host_model'),
    Node('iris.provenance','1.0.0','iris.source.ready','iris.provenance.recorded','local'),
    Node('iris.verify','1.0.0','iris.model.result','iris.verify.result','local'),
    Node('iris.record','1.0.0','iris.verify.result','iris.record.ready','local'),
    Node('iris.deliver','1.0.0','iris.record.ready','iris.delivered','local'),
    Node('iris.loopback','1.0.0','iris.delivered','iris.loopback.ready','local'),
)
KNOWLEDGE_NODES=(
    Node('iris.knowledge.search','1.0.0','iris.intake.ready','iris.knowledge.located','host_tool'),
    Node('iris.knowledge.read','1.0.0','iris.knowledge.located','iris.knowledge.read','host_tool'),
    Node('iris.knowledge.resume','1.0.0','iris.knowledge.read','iris.source.ready','local'),
)
ARTIFACT_NODES=(
    Node('iris.artifact.build','1.0.0','iris.verify.result','iris.artifact.built','local'),
    Node('iris.artifact.prepare','1.0.0','iris.artifact.built','iris.artifact.prepared','local'),
    Node('iris.artifact.write','1.0.0','iris.artifact.prepared','iris.artifact.written','local'),
    Node('iris.artifact.readback','1.0.0','iris.artifact.written','iris.artifact.readback','local'),
    Node('iris.artifact.render','1.0.0','iris.artifact.readback','iris.artifact.preview','local'),
    Node('iris.artifact.deliver','1.0.0','iris.artifact.preview','iris.delivered','local'),
)
WORKFLOWS = {'command-analysis.v1': ('iris.intake','iris.model.analyze','iris.verify','iris.record','iris.deliver','iris.loopback'),
             'runtime-state-analysis.v1': tuple(n.node_id for n in NODES if n.node_id!='iris.provenance'),
             'runtime-state-analysis.v2': tuple(n.node_id for n in NODES),
             'knowledge-source-analysis.v1': ('iris.intake',*(n.node_id for n in KNOWLEDGE_NODES),'iris.model.analyze','iris.verify','iris.record','iris.deliver','iris.loopback'),
             'report-artifact.v1': ('iris.intake','iris.model.analyze','iris.verify',*(n.node_id for n in ARTIFACT_NODES),'iris.loopback'),
             'knowledge-artifact.v1': ('iris.intake',*(n.node_id for n in KNOWLEDGE_NODES),'iris.model.analyze','iris.verify',*(n.node_id for n in ARTIFACT_NODES),'iris.loopback')}
JOINS={'runtime-state-analysis.v2':{'join_id':'verification-inputs.v1','required_events':['iris.model.result','iris.provenance.recorded'],'output_event':'iris.verification.inputs'}}


def flow(workflow: str):
    if workflow not in WORKFLOWS:
        raise RuntimeGuardError('EVENT_WORKFLOW_NOT_REGISTERED')
    by_id = {n.node_id:n for n in NODES+KNOWLEDGE_NODES+ARTIFACT_NODES}
    result = []
    prior = 'iris.intake.v1'
    for node_id in WORKFLOWS[workflow]:
        node = by_id[node_id]
        # The plain command path has no source node. Declare the alternate event binding.
        if node_id == 'iris.model.analyze' and workflow in ('command-analysis.v1','report-artifact.v1'):
            node = Node(node.node_id,node.version,'iris.intake.ready',node.output_event,node.mode)
        if workflow in JOINS and node_id=='iris.verify':
            node=Node(node.node_id,'2.0.0',JOINS[workflow]['output_event'],node.output_event,node.mode)
        if workflow not in JOINS and node.input_event != prior:
            raise RuntimeGuardError('EVENT_REGISTRY_TRANSITION_INVALID')
        result.append(node)
        prior = node.output_event
    return tuple(result)


_MODULES={'iris.intake':'intake','iris.source.read':'source_read','iris.model.analyze':'model_analyze','iris.provenance':'provenance','iris.verify':'verify','iris.record':'record','iris.deliver':'deliver','iris.loopback':'loopback','iris.knowledge.search':'knowledge_search','iris.knowledge.read':'knowledge_read','iris.knowledge.resume':'knowledge_resume',**{n.node_id:'artifact_'+n.node_id.rsplit('.',1)[1] for n in ARTIFACT_NODES}}


def subscriptions(workflow,event_type):
    return tuple(node for node in flow(workflow) if node.input_event==event_type)


def binding(workflow,event_type,node_id=None):
    matching=[node for node in subscriptions(workflow,event_type) if node_id is None or node.node_id==node_id]
    if len(matching)!=1:
        raise RuntimeGuardError('EVENT_REGISTRY_BINDING_NOT_UNIQUE')
    return matching[0]


def definition(workflow):
    nodes = [vars(n) | {'script_sha256':sha256((Path(__file__).parent/'nodes'/(('verify_join' if n.node_id=='iris.verify' and n.version=='2.0.0' else _MODULES[n.node_id])+'.py')).read_bytes()).hexdigest()} for n in flow(workflow)]
    result={'registry_id': 'iris.event-runtime.v1','workflow_id':workflow,'nodes':nodes}
    if workflow in JOINS:
        result['joins']=[JOINS[workflow]]
        result['registry_sha256']=sha({'nodes':nodes,'joins':result['joins']})
    else: result['registry_sha256']=sha(nodes)
    for n in result['nodes']:
        module='verify_join' if n['node_id']=='iris.verify' and n['version']=='2.0.0' else _MODULES[n['node_id']]
        n['script_path']='iris_core_runtime/event_runtime/nodes/'+module+'.py'
    return result
