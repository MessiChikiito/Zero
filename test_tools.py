from tools.bootstrap import load_tools
from tools.registry import tools_registry

load_tools()
print(tools_registry.list_tools())
