from setuptools import setup, find_packages

setup(
    name="trading-skill",
    version="1.0.0",
    description="Self-improving Kalshi climate trading agent",
    packages=find_packages(),
    py_modules=["cli", "run_api", "config", "strategy", "backtester",
                "idea_engine", "kalshi_client", "pitfall_detector",
                "real_data_loader", "research_journal", "data_explorer"],
    install_requires=[
        "anthropic>=0.39.0",
        "requests>=2.31.0",
        "python-dotenv>=1.0.0",
        "numpy>=1.24.0",
        "pandas>=2.0.0",
        "scikit-learn>=1.2.0",
        "xgboost>=1.7.0",
        "fastapi>=0.104.0",
        "uvicorn[standard]>=0.24.0",
    ],
    entry_points={
        "console_scripts": [
            "trading=cli:main",
            "trading-api=run_api:main",
        ],
    },
)
