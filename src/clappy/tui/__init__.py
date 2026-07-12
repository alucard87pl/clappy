"""Textual TUI over ``clappy.core``.

A full client: load + browse a spec, then fill a request form (params, JSON body, inline
auth) and send it, viewing the response inline. All request logic is reused from
``clappy.core`` — the TUI only presents it.
"""
