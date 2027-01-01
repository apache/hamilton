==============
Packaging
==============

Subgraph packaging for Hamilton dataflows. A :class:`hamilton.packaging.NodePackage`
carves a group of nodes out of a driver's built internal graph (``Driver.graph``) and
treats it as a first-class, reusable unit that records the nodes it provides, the
external dependencies it requires, the configuration keys it needs, and the dependency
edges among them. Packages serialize to JSON manifests for export and import, validate
for compatibility against a host dataflow's graph, detect conflicts against other
packages, and compose deterministically into larger packages. Packages supplied with
``Builder.with_packages(...)`` are enforced when the driver is built.

Sharing nodes between projects
------------------------------

A package is a contract, not an implementation. The functions are still distributed as a
Hamilton module, for example in a Python library; the manifest travels with it and tells
the receiving project what the module provides and needs.

The publishing project extracts the contract from a driver and exports it:

.. code-block:: python

    # increments.py, the module being shared
    def add_one(number: int) -> int:
        return number + 1

.. code-block:: python

    from hamilton import driver
    from hamilton.packaging import NodePackage, export_package

    import increments
    import publisher_sources  # defines `number`

    dr = driver.Builder().with_modules(publisher_sources, increments).build()
    package = NodePackage.from_graph(dr.graph, ["add_one"], "increments", version=2)
    export_package(package, "increments.json")

The receiving project first checks the contract against its own dataflow. This needs only
the manifest, not the module:

.. code-block:: python

    from hamilton import driver
    from hamilton.packaging import import_manifest, validate_package

    import host_sources  # defines its own `number`

    manifest = import_manifest("increments.json")
    host = driver.Builder().with_modules(host_sources).build()
    print(validate_package(manifest, host.graph, minimum_version=2))

It then adds the module, which supplies the nodes, and registers the manifest, which makes
the build fail if the module and the contract ever drift apart:

.. code-block:: python

    import increments

    dr = (
        driver.Builder()
        .with_modules(host_sources, increments)
        .with_packages(manifest)
        .build()
    )
    dr.execute(["add_one"])

Registering a package without its module fails with a ``missing_node`` problem.

A manifest names its types rather than holding them. Builtin types, ``typing`` generics,
and unions of them are checked in full, and other classes are compared by name along the
host type's base classes. A type that cannot be decided that way is accepted by
``validate_package``; Hamilton checks the real annotations once the module is added.

NodePackage
-----------

.. autoclass:: hamilton.packaging.NodePackage
   :members:

PackageManifest
---------------

.. autoclass:: hamilton.packaging.PackageManifest
   :members:

Validation results
------------------

.. autoclass:: hamilton.packaging.ValidationReport
   :members:

.. autoclass:: hamilton.packaging.ValidationProblem
   :members:

Conflicts
---------

.. autoclass:: hamilton.packaging.PackageConflict
   :members:

Diffs
-----

.. autoclass:: hamilton.packaging.ManifestDiff
   :members:

Errors
------

.. autoclass:: hamilton.packaging.PackagingError

.. autoclass:: hamilton.packaging.PackageValidationError

.. autoclass:: hamilton.packaging.PackageConflictError

Module-level helpers
--------------------

.. autofunction:: hamilton.packaging.validate_package

.. autofunction:: hamilton.packaging.find_conflicts

.. autofunction:: hamilton.packaging.compose_packages

.. autofunction:: hamilton.packaging.diff_manifests

.. autofunction:: hamilton.packaging.export_package

.. autofunction:: hamilton.packaging.import_manifest

Driver integration
------------------

Packages integrate with the driver lifecycle:

* ``Builder.with_packages(*node_packages)`` declares the packages, or imported manifests,
  a dataflow must implement. It does not add nodes; supply the implementing modules with
  ``Builder.with_modules(...)``.
* Building a driver checks that its graph implements every declared package, raising
  :class:`hamilton.packaging.PackageValidationError` when it does not.
* ``Driver.list_packages()`` returns the declared packages and
  ``Driver.validate_packages()`` returns one report per package.
