"""Spec 005: retrieval over the pricer's documents, served as the ``search_docs`` tool.

`passages`, `corpus` and `manifest` need nothing beyond pydantic; only `index` imports LlamaIndex
(the ``[retrieval]`` extra), so importing this package never needs it.
"""
