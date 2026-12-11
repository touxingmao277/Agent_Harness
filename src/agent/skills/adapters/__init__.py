"""服务端拥有并审核的已下载 Skill 执行适配器。"""

from .registry import AdapterRecord, AdapterRegistry, hash_adapter_tree

__all__ = ["AdapterRecord", "AdapterRegistry", "hash_adapter_tree"]
