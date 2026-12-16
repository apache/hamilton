===========================
lifecycle.NodeExecutionHook
===========================


.. autoclass:: hamilton.lifecycle.api.NodeExecutionHook
   :special-members: __init__
   :members:
   :inherited-members:

Observing saver outcomes
------------------------

With a synchronous :class:`~hamilton.driver.Driver`, implement
``run_after_node_execution`` to observe the outcome of a saver node, a node
declared to save or return data. Register the hook with
:meth:`~hamilton.driver.Builder.with_adapters`. Select callbacks whose
``node_tags.get("hamilton.data_saver") is True`` and use the full ``node_name``
as the saver's ID. At the top level, ``@save_to`` uses the configured
``output_name_`` when supplied. An ``@datasaver()`` uses the name of the node
created for the decorated function. A ``to.*`` materializer added with
``Builder.with_materializers()`` uses the configured ``id``. A saver inside
a :doc:`reusable subgraph </reference/decorators/subdag>` includes that
subgraph's namespace in its name, for example ``batch.orders_export``.
Several savers can share an upstream node and still have different IDs.
An ordinary node can also return a dictionary that looks like saver metadata,
so filter by tag.

This example requests an orders export while leaving a separate audit export
outside the requested nodes' dependencies. It then requests the orders export
again, this time with a destination whose parent directory does not exist.
The observer reports the node outcome, while the file checks verify the local
side effects.

.. code-block:: python

   from pathlib import Path
   from tempfile import TemporaryDirectory
   from typing import Any

   from hamilton import driver
   from hamilton.ad_hoc_utils import create_temporary_module
   from hamilton.function_modifiers import datasaver
   from hamilton.io.materialization import to
   from hamilton.lifecycle import NodeExecutionHook


   class SaverObserver(NodeExecutionHook):
       def run_before_node_execution(self, **kwargs: Any) -> None:
           pass

       def run_after_node_execution(
           self,
           *,
           node_name: str,
           node_tags: dict[str, Any],
           success: bool,
           error: Exception | None,
           result: Any,
           **kwargs: Any,
       ) -> None:
           if node_tags.get("hamilton.data_saver") is True:
               print(node_name, success, error, result)


   def orders() -> str:
       return "order-1\n"


   @datasaver()
   def orders_export(orders: str, orders_path: str) -> dict:
       Path(orders_path).write_text(orders, encoding="utf-8")
       return {"path": orders_path}


   with TemporaryDirectory() as directory:
       orders_path = Path(directory) / "orders.txt"
       audit_path = Path(directory) / "audit.txt"
       dr = (
           driver.Builder()
           .with_modules(create_temporary_module(orders, orders_export))
           .with_materializers(
               to.file(id="audit_export", dependencies=["orders"], path=str(audit_path))
           )
           .with_adapters(SaverObserver())
           .build()
       )

       dr.execute(["orders_export"], inputs={"orders_path": str(orders_path)})
       assert orders_path.read_text(encoding="utf-8") == "order-1\n"
       assert not audit_path.exists()

       missing_path = Path(directory) / "missing" / "orders.txt"
       try:
           dr.execute(["orders_export"], inputs={"orders_path": str(missing_path)})
       except FileNotFoundError:
           assert not missing_path.exists()
       else:
           raise AssertionError("Expected the saver to raise FileNotFoundError")

Expected observations are ``orders_export`` with ``success=True``,
``error=None``, and the returned path dictionary, followed by
``orders_export`` with ``success=False``, a ``FileNotFoundError``, and
``result=None``. There is no callback for ``audit_export`` in either run.
In application code, define the dataflow functions in a module and pass that
module to ``with_modules``.

What the callback tells you
~~~~~~~~~~~~~~~~~~~~~~~~~~~

* When node execution returns normally, the after-hook receives
  ``success=True`` and the value returned by the saver or execution adapter.
  Saver metadata has a saver-specific format. The node ID identifies the
  graph node, and determining the storage destination requires knowledge of
  that saver.
* A custom saver should raise an ``Exception`` subclass to signal failure.
  If that exception escapes node execution, the after-hook receives
  ``success=False``, the exception in ``error``, and ``result=None``. The
  exception propagates to the caller if the after-hooks return normally.
  A failing after-hook can replace the saver exception. Side effects can
  already have occurred before the saver raised.
* An interruption such as ``KeyboardInterrupt`` can leave the callback with
  ``success=True``, ``error=None``, and ``result=None`` while the interruption
  propagates. Use the outcome of ``Driver.execute()`` to determine whether the
  whole run succeeded.
* An ``InMemoryResult`` saver (``to.memory``) can return data and report
  success without writing it. A :doc:`cache hit </concepts/caching>` for a
  saver configured to reuse results can report success with metadata from
  a previous execution. To establish a fresh or durable write, use evidence
  from the saver or storage system that provides the guarantee you need.
  Older caches used a shared result for each saver across all its inputs.
  The first lookup of each entry saved in that format executes the saver again.
* Requesting an output selects a node and its dependencies. A saver outside
  that selection is skipped. Passing a saver value through ``overrides``
  supplies the result directly and bypasses the saver and its hooks.
  Overriding only the data it consumes still lets a requested saver run
  using that replacement data.
