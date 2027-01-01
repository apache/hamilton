# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

import inspect
from typing import Any

from kedro.pipeline.node import Node as KNode
from kedro.pipeline.pipeline import Pipeline as KPipeline

from hamilton import driver, graph
from hamilton.function_modifiers.expanders import extract_fields
from hamilton.lifecycle import base as lifecycle_base
from hamilton.node import Node as HNode


def _returns_dict() -> dict: ...


def _name_outputs(node_result: Any, outputs: list[str] | dict[str, str]) -> dict[str, Any]:
    """Map the result of a Kedro node to its dataset names, with the same checks as Kedro.

    A dictionary returned for a list of outputs, which Kedro rejects, is used as it is.

    :param node_result: the value the function of the node returned.
    :param outputs: the dataset names in the order of the returned tuple or list, or a mapping
        of the keys of the returned dictionary to the dataset names.
    :return: the value of each dataset.
    :raises ValueError: if the result does not match the outputs.
    """
    if isinstance(outputs, dict):
        if not isinstance(node_result, dict):
            raise ValueError(
                f"The Kedro node has a dictionary of outputs, but it returned {type(node_result)}."
            )
        if node_result.keys() != outputs.keys():
            raise ValueError(
                f"The Kedro node has the output keys {list(outputs)}, "
                f"but it returned the keys {list(node_result)}."
            )
        return {name: node_result[key] for key, name in outputs.items()}
    if isinstance(node_result, dict):
        return node_result
    if not isinstance(node_result, (list, tuple)):
        raise ValueError(
            f"The Kedro node has a list of outputs, but it returned {type(node_result)}."
        )
    if len(node_result) != len(outputs):
        raise ValueError(
            f"The Kedro node has {len(outputs)} outputs, but it returned {len(node_result)}."
        )
    return dict(zip(outputs, node_result, strict=True))


def expand_k_node(base_node: HNode, outputs: list[str] | dict[str, str]) -> list[HNode]:
    """Manually apply `@extract_fields()` on a Hamilton node.Node for a Kedro
    node that specifies >1 `outputs`.

    The number of nodes == len(outputs) + 1 because it includes the `base_node`

    :param outputs: the dataset names in the order of the returned tuple or list, or a mapping
        of the keys of the returned dictionary to the dataset names.
    """
    names = list(outputs.values()) if isinstance(outputs, dict) else outputs
    base_node = base_node.transform_output(lambda result, _: _name_outputs(result, outputs), dict)
    # NOTE isinstance(Any, type) is False for Python < 3.11
    extractor = extract_fields(fields={name: Any for name in names})
    # the function of the Kedro node can have any return annotation, and it must not be changed
    extractor.validate(_returns_dict)
    return list(extractor.transform_node(base_node, {}, _returns_dict))


def k_node_to_h_nodes(node: KNode) -> list[HNode]:
    """Convert a Kedro node to a list of Hamilton nodes.
    If the Kedro node specifies 1 output, generate 1 Hamilton node.
    If it generate >1 output, generate len(outputs) + 1 to include the base node + extracted fields.
    """
    # `node.outputs` only lists the dataset names: it has neither the keys of a dictionary nor
    # whether a single output was given as a list
    k_outputs = node._outputs
    # determine if more than one output
    node_names = []
    if isinstance(node.outputs, list):
        node_names.extend(node.outputs)
    elif isinstance(node.outputs, dict):
        node_names.extend(node.outputs.values())

    # determine the base node name
    if len(node_names) == 1:
        base_node_name = node_names[0]
    elif isinstance(node.outputs, str):
        base_node_name = node.outputs
    else:
        base_node_name = node.func.__name__

    func_sig = inspect.signature(node.func)
    params = func_sig.parameters.values()
    output_type = func_sig.return_annotation
    if output_type is None:
        # manually creating `hamilton.node.Node` doesn't accept `typ=None`
        output_type = type[None]  # NoneType is introduced in Python 3.10

    base_node = HNode(
        name=base_node_name,
        typ=output_type,
        doc_string=getattr(node.func, "__doc__", ""),
        callabl=node.func,
        originating_functions=(node.func,),
    )

    # if Kedro node defines multiple outputs, use `@extract_fields()`
    if len(node_names) > 1:
        h_nodes = expand_k_node(base_node, k_outputs)
    elif len(node_names) == 1 and not isinstance(k_outputs, str):
        h_nodes = [
            base_node.transform_output(
                lambda result, _: _name_outputs(result, k_outputs)[base_node_name], Any
            )
        ]
    else:
        h_nodes = [base_node]

    # remap the function parameters to the node `inputs` and clean Kedro `parameters` name
    new_params = {}
    for param, k_input in zip(params, node.inputs, strict=False):
        if k_input.startswith("params:"):
            k_input = k_input.partition("params:")[-1]

        new_params[param.name] = k_input

    h_nodes = [n.reassign_inputs(input_names=new_params) for n in h_nodes]

    return h_nodes


def kedro_pipeline_to_driver(
    *pipelines: KPipeline,
    builder: driver.Builder | None = None,
) -> driver.Driver:
    """Convert one or mode Kedro `Pipeline` to a Hamilton `Driver`.
    Pass a Hamilton `Builder` to include lifecycle adapters in your `Driver`.

    :param pipelines: one or more Kedro `Pipeline` objects
    :param builder: a Hamilton `Builder` to use when building the `Driver`
    :return: the Hamilton `Driver` built from Kedro `Pipeline` objects.

    .. code-block: python

        from hamilton import driver
        from hamilton.plugins import h_kedro

        builder = driver.Builder().with_adapters(tracker)

        dr = h_kedro.kedro_pipeline_to_driver(
            data_science.create_pipeline(),  # Kedro Pipeline
            data_processing.create_pipeline(),  # Kedro Pipeline
            builder=builder
        )
    """
    # generate nodes
    h_nodes = []
    for pipe in pipelines:
        for node in pipe.nodes:
            h_nodes.extend(k_node_to_h_nodes(node))

    # resolve dependencies
    h_nodes = graph.update_dependencies(
        {n.name: n for n in h_nodes},
        lifecycle_base.LifecycleAdapterSet(),
    )

    builder = builder or driver.Builder()
    dr = builder.build()
    # inject function graph in Driver
    dr.graph = graph.FunctionGraph(
        h_nodes, config={}, adapter=lifecycle_base.LifecycleAdapterSet(*builder.adapters)
    )
    # reapply lifecycle hooks
    if dr.adapter.does_hook("post_graph_construct", is_async=False):
        dr.adapter.call_all_lifecycle_hooks_sync(
            "post_graph_construct", graph=dr.graph, modules=dr.graph_modules, config={}
        )
    return dr
