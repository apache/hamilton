==============================
Microservice
==============================

While we've mainly been discussing running Apache Hamilton in a batch environment, it can easily be used
in a microservice/online setting. This is valuable if you want insight into exactly how your endpoints
transform/load data, or if you want to execute the same transforms you did in batch in an online setting.

The `async example <https://github.com/apache/hamilton/tree/main/examples/async>`_
shows how to run a Hamilton dataflow inside FastAPI with ``AsyncDriver``. Use this
approach when your nodes perform asynchronous I/O, such as awaiting request bodies,
database queries, or HTTP calls. If your dataflow is synchronous, the regular
``Driver`` in the :doc:`FastAPI integration guide <../integrations/fastapi>` is sufficient.

FastAPI lifecycle
-----------------

Build the driver once when the application starts and reuse it across requests.
The example uses FastAPI's lifespan handler because building ``AsyncDriver`` is
asynchronous:

.. code-block:: python

    from contextlib import asynccontextmanager

    import fastapi
    from hamilton import async_driver

    import async_module

    driver = None

    @asynccontextmanager
    async def lifespan(app: fastapi.FastAPI):
        global driver
        builder = async_driver.Builder().with_modules(async_module)
        driver = await builder.build()
        yield

    app = fastapi.FastAPI(lifespan=lifespan)

    @app.post("/execute")
    async def execute(request: fastapi.Request) -> dict:
        result = await driver.execute(
            ["pipeline"],
            inputs={"request": request},
        )
        return result

The endpoint awaits ``AsyncDriver.execute`` and passes the FastAPI request as a
dataflow input. In the example, ``request_raw`` is an ``async def`` node that awaits
``request.json()``. The remaining nodes can then consume the parsed request like
ordinary Hamilton inputs. An awaitable input can also be a task; the async graph
adapter awaits it before running nodes that depend on it.

Running the example
-------------------

From ``examples/async``, install the dependencies from ``requirements.txt`` and
start the server:

.. code-block:: bash

    cd examples/async
    pip install -r requirements.txt
    uvicorn fastapi_example:app

In another terminal, call the endpoint:

.. code-block:: bash

    curl -X POST 'http://localhost:8000/execute' \
      -H 'accept: application/json' \
      -d '{}'

With the example's external HTTP request available, the response has the shape:

.. code-block:: json

    {"pipeline":{"computation1":false,"computation2":true}}

``async_module.py`` calls ``httpbin.org`` in ``some_data``, so running the complete
example requires outbound network access. The optional ``/execute_tracker`` endpoint
adds Hamilton UI tracking when a local UI server is available; see the example
``README`` for setup details.

Limitations
-----------

Async execution is experimental. In particular, some decorator combinations, such
as ``extract_outputs`` on async functions, may not await the wrapped output correctly.
See the `example README <https://github.com/apache/hamilton/blob/main/examples/async/README.md>`_
for current caveats and data-quality support.
