"""Durable metadata stores.

Each backend lives in its own module so optional drivers load only when used:

- ``agmodelselect.stores.sqlite``: standard library, no extra needed.
- ``agmodelselect.stores.postgres``: requires the ``postgres`` extra.
- ``agmodelselect.stores.redis``: requires the ``redis`` extra.
"""
