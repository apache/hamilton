=============
Visualization
=============

After assembling the dataflow, several visualization features become available to the Driver. Apache Hamilton dataflow visualizations are great for documentation because they are directly derived from the code.

On this page, you'll learn:

- the available visualization functions
- how to answer lineage questions
- how to apply a custom style to your visualization

For this page, we'll assume we have the following dataflow and Driver:

.. code-block:: python

    # my_dataflow.py
    def A() -> int:
        """Constant value 35"""
        return 35

    def B(A: int) -> float:
        """Divide A by 3"""
        return A / 3

    def C(A: int, B: float) -> float:
        """Square A and multiply by B"""
        return A**2 * B

    def D(A: int) -> str:
        """Say `hello` A times"""
        return "hello "

    def E(D: str) -> str:
        """Say hello*A world"""
        return D + "world"

    # run.py
    from hamilton import driver
    import my_dataflow

    dr = driver.Builder().with_modules(my_dataflow).build()


Available visualizations
------------------------

View full dataflow
~~~~~~~~~~~~~~~~~~

During development and for documentation, it's most useful to view the full dataflow and all nodes.

.. code-block:: python

    dr.display_all_functions(...)

.. image:: _visualization/display_all.png
    :height: 200px

View executed dataflow
~~~~~~~~~~~~~~~~~~~~~~

Visualizing exactly which nodes were executed is more helpful than viewing the full dataflow when logging driver execution (e.g., ML experiments).

You should produce the visualization before executing the dataflow. Otherwise, the figure won't be generated if the execution fails first.

.. code-block:: python

    # pull variables to ensure .execute() and
    # .visualize_execution() receive the same
    # arguments
    final_vars = ["A", "C", "E"]
    inputs = dict()
    overrides = dict(B=36.1)

    dr.visualize_execution(
        final_vars=final_vars,
        inputs=inputs,
        overrides=overrides,
    )
    dr.execute(
        final_vars=final_vars,
        inputs=inputs,
        overrides=overrides,
    )

.. image:: _visualization/execution.png
    :height: 250px

An equivalent method is available if you're using materialization.

.. code-block:: python

    materializer =  to.json(
        path="./out.json",
        dependencies=["C", "E"],
        combine=base.DictResult(),
        id="results_to_json",
    )
    additional_vars = ["A"]
    inputs = dict()
    overrides = dict(B=36.1)

    dr.visualize_materialization(
        materializer,
        additional_vars=additional_vars,
        inputs=inputs,
        overrides=dict(B=36.1),
        output_file_path="dag.png"
    )
    dr.materialize(
        materializer,
        additional_vars=additional_vars,
        inputs=inputs,
        overrides=dict(B=36.1),
    )

.. image:: _visualization/materialization.png
    :height: 250px


Learn more about :doc:`materialization`.

View node dependencies
----------------------

Representing data pipelines, ML experiments, or LLM applications as a dataflow helps reason about the dependencies between operations. The Hamilton Driver has the following utilities to select and return a list of nodes (to learn more :doc:`../how-tos/use-hamilton-for-lineage`):

- ``.what_is_upstream_of(*node_names: str)``
- ``.what_is_downstream_of(*node_names: str)``
- ``.what_is_the_path_between(upstream_node_name: str, downstream_node_name: str)``

These functions are wrapped into their visualization counterparts:

Display ancestors of ``B``:

.. code-block:: python

    dr.display_upstream(["B"])

.. image:: _visualization/upstream.png
    :height: 200px

Display descendants of ``D`` and its immediate parents (``A`` only).

.. code-block:: python

    dr.display_downstream(["D"])

.. image:: _visualization/downstream.png
    :height: 200px

Filter nodes to the necessary path:

.. code-block:: python

    dr.visualize_path-between("A", "C")
    # dr.visualize_path-between("C", "D") would return
    # ValueError: No path found between C and D.

.. image:: _visualization/between.png
    :height: 200px

Configure your visualization
----------------------------

All of the above visualization functions share parameters to customize the visualization (e.g., hide legend, hide inputs). Learn more by reviewing the API reference for `Driver.display_all_functions() <https://hamilton.apache.org/reference/drivers/Driver/#hamilton.driver.Driver.display_all_functions>`_; parameters should apply to all other visualizations.

Grouping and deduplicating inputs
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

By default, each function's external inputs appear together in one input box.
Set ``group_inputs=False`` to show one box per input instead. Combine it with
``deduplicate_inputs=True`` to share each input box across the functions that
need it:

.. code-block:: python

    from hamilton import ad_hoc_utils, driver

    def a_plus_b(a: int, b: int) -> int:
        return a + b

    def a_times_2(a: int) -> int:
        return a * 2

    def b_times_2(b: int) -> int:
        return b * 2

    module = ad_hoc_utils.create_temporary_module(a_plus_b, a_times_2, b_times_2)
    example = driver.Builder().with_modules(module).build()
    example.visualize_execution(
        ["a_plus_b", "a_times_2", "b_times_2"],
        inputs={"a": 1, "b": 2},
        group_inputs=False,
        deduplicate_inputs=True,
    )

For functions that take ``a``, ``b``, or both, this draws one box for ``a`` and
one for ``b``. With grouping enabled, deduplication shares only identical input
sets, so a function requiring both inputs still has a separate ``a, b`` box.
With deduplication disabled, each function has its own boxes. ``hide_inputs=True``
hides input boxes in either mode. These options apply to all the visualization
methods above.

Custom node labels with display_name
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Use the ``@tag`` decorator with ``display_name`` to show human-readable labels in visualizations while keeping valid Python identifiers as function names. This is useful for creating presentation-ready diagrams or adding business-friendly names:

.. code-block:: python

    from hamilton.function_modifiers import tag

    @tag(display_name="Parse Raw JSON")
    def parse_raw_json(raw_data: str) -> dict:
        return json.loads(raw_data)

    @tag(display_name="Transform to DataFrame")
    def transform_to_df(parse_raw_json: dict) -> pd.DataFrame:
        return pd.DataFrame(parse_raw_json)

When visualized, nodes will display "Parse Raw JSON" and "Transform to DataFrame" instead of their function names. This keeps your code Pythonic while making visualizations more readable for stakeholders.

Note that ``display_name`` only affects visualization labels - the actual node names used in code and execution remain the function names.

.. _custom-visualization-style:

Apply custom style
~~~~~~~~~~~~~~~~~~

By default, each node is labeled with name and type, and stylized (shape, color, outline, etc.). By passing a function to the parameter ``custom_style_function``, you can customize the node style based on its attributes. This pairs nicely with the ``@tag`` function modifier (learn more :ref:`tag-decorators`)

Your own custom style function must:

1. Use only keyword arguments, taking in ``node`` and ``node_class``.
2. Return a tuple ``(style, node_class, legend_name)`` where:
    - ``style``: dictionary of valid graphviz node style attributes.
    - ``node_class``: class used to style the default visualization - we recommend returning the input ``node_class``
    - ``legend_name``: text to display in the legend. Return ``None`` for no legend entry.
3. For the execution-focused visualizations, your custom styles are applied before the modifiers for outputs and overrides are applied.

If you need more customization, we suggest getting the graphviz object produced, and modifying it directly.

This `online graphviz editor <https://edotor.net/>`_ can help you get started!

.. code-block:: python

    def custom_style(
        *, node: graph_types.HamiltonNode, node_class: str
    ) -> Tuple[dict, Optional[str], Optional[str]]:
        """Custom style function for the visualization.

        :param node: node that Apache Hamilton is styling.
        :param node_class: class used to style the default visualization
        :return: a triple of (style, node_class, legend_name)
        """
        if node.type in [float, int]:
            style = ({"fillcolor": "aquamarine"}, node_class, "numbers")

        else:
            style = ({}, node_class, None)

        return style

    dr.display_all_functions(custom_style_function=custom_style)


.. image:: _visualization/custom_style.png
    :height: 250px


See the `full code example <https://github.com/apache/hamilton/tree/main/examples/styling_visualization>`_ for more details.
