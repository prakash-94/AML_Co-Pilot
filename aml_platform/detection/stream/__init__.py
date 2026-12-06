"""The fast path: decide each payment from facts held in memory (D-125). state.py keeps the facts,
engine.py decides, replay.py feeds recorded payments through and compares with Gold.

It runs in one process on one computer. A bank would need a streaming system that keeps this state
safely across machines; nothing here connects to a payment system.
"""
