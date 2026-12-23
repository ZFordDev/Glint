from .base import BaseWidget
from .metrics import CpuTempWidget, CpuWidget, DiskWidget, GpuTempWidget, GpuUsageWidget, NetworkWidget, RamWidget

WIDGET_TYPES = {
    "cpu": CpuWidget,
    "cpu_temp": CpuTempWidget,
    "ram": RamWidget,
    "disk": DiskWidget,
    "gpu_temp": GpuTempWidget,
    "gpu_usage": GpuUsageWidget,
    "network": NetworkWidget,
}

__all__ = ["WIDGET_TYPES", "BaseWidget"]
