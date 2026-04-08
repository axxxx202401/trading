"""项目级配置入口：环境文件加载路径等。"""

from config.env_bootstrap import load_project_dotenv, project_root

__all__ = ["load_project_dotenv", "project_root"]
