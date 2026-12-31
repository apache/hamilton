========
Glossary
========

Before we dive into the concepts, let's clarify the terminology we'll be using:

.. list-table::
   :header-rows: 0

   * - Directed Acyclic Graph (DAG)
     - A `directed acyclic graph <https://en.wikipedia.org/wiki/Directed\_acyclic\_graph>`_ is a computer \
       science/mathematics term for representing the world with "nodes" and "edges", where "edges" only flow in one \
       direction. It is called a graph because it can be drawn and visualized.
   * - Dataflow
     - The organization of functions and dependencies. This is a DAG -- it's directed (one function is running before \
       the other), acyclic, (there are no cycles, i.e., no function runs before itself), and a graph (it is easily \
       naturally represented by nodes and edges) and can be represented visually. See :doc:`node`.
   * - Node |
       Hamilton node |
       Transform
     - A single step in the dataflow DAG. An external node gets its value from config or inputs.
       See :doc:`node`.
   * - Function |
       Python function |
       Hamilton function |
       Node definition
     - By default, a Python function defines one node. Its name gives the node its name and its
       parameters identify its dependencies. Function modifiers can exclude the function from
       the graph, rename the node, or generate multiple nodes. See :doc:`node`.
   * - Module |
       Python module
     - Python code organized into a ``.py`` file. These are natural groupings of functions that turn to a set of nodes. See :doc:`best-practices/code-organization` for more details.
   * - Driver |
       Hamilton Driver
     - An object that loads Python modules to build a dataflow. It is responsible for visualizing and executing the \
       dataflow. See :doc:`driver`.
   * - script |
       runner |
       driver code
     - The piece of code where you create the Driver and execute the dataflow to get results.
   * - Config
     - Values you supply when building the driver. They can shape the DAG and supply values
       for external nodes across runs. See :doc:`driver`.
   * - Inputs
     - Values you supply for external nodes for one run. Hamilton raises a ``ValueError``
       if a key appears in both ``config`` and ``inputs``.
   * - Overrides
     - Values you supply in place of computed results for one run. Hamilton skips the
       computation of each overridden node.
   * - Function modifier
     - A Python decorator that tells Hamilton how to build nodes from a function.
       For example, ``@config.when`` selects a function based on config and ``@parameterize``
       creates multiple nodes. You can still call the original function directly.
       See :doc:`function-modifiers`.
   * - Adapter
     - A **data adapter** is a ``DataLoader`` or ``DataSaver`` class registered by name.
       A **lifecycle adapter** implements hooks, methods, or validators and can be passed
       to ``Builder.with_adapters()``. A **legacy graph adapter** subclasses ``HamiltonGraphAdapter``.
   * - Result builder
     - Combines the requested outputs into the return value of ``execute()``. By default,
       ``driver.Builder`` installs no result builder, so you get a dictionary, as with ``DictResult``.
       The legacy ``Driver(config, module)`` uses ``PandasDataFrameResult`` by default.
   * - Materializer
     - Use ``from_`` and ``to`` with ``Driver.materialize()`` to load and save data. Like
       ``@load_from`` and ``@save_to``, these select a registered data adapter by name and type.
       See :doc:`materialization`.
   * - Data loader and saver decorators
     - ``@dataloader`` and ``@datasaver`` use your functions directly, without the registry.
       A loader returns the data and read metadata. A saver returns write metadata.

For contributors
----------------

.. list-table::

   * - Modifier phases
     - In ``hamilton/function_modifiers/base.py``, ``resolve_nodes()`` applies resolvers,
       creators, injectors, expanders, transformers, and decorators in that order.
       ``NodeDecorator`` is the base class for the final phase. For example, ``@tag``
       adds metadata to nodes in this phase.
   * - Hooks, methods, and validators
     - Multiple **hooks** can observe or augment the same lifecycle event. A **method**
       replaces one step of execution. Only one adapter can implement each method,
       counting synchronous and asynchronous implementations separately.
       **Validators** check nodes or the graph when the driver builds it.
   * - Extensions and plugin modules
     - Both live in ``hamilton/plugins/``. By default, the registry in ``hamilton/registry.py``
       loads ``<lib>_extensions.py`` modules to register types and data adapters.
       Users import ``h_<lib>.py`` modules explicitly for adapters and helpers.
