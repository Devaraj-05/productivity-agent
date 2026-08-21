"""Coffee shop manager productivity agent — ADK on Cloud Run sandboxes.

Deliberately does *not* import `agent` here. Building the agent constructs a Vertex model
client and reads configuration; importing a leaf module like `coffee_mgr.approval` should
do neither, which is what keeps the test suite runnable without credentials.
"""
