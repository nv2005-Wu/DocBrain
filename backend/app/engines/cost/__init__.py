"""成本核算门面。

CostOptimizer 是纯计算（无 IO、无状态），因此不放在 agents 下：
它不参与决策，只被 cost 阶段与工具层调用。
"""

from app.engines.cost.optimizer import CostOptimizer

__all__ = ["CostOptimizer"]
