"""帶「擁有者」的註冊表。實作在 core（閘與範本也要用），這裡保留舊的匯入路徑。"""

from qcs.core.registry import Registry, with_owner

__all__ = ["Registry", "with_owner"]
