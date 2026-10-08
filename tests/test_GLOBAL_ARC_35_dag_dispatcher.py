# tests/test_GLOBAL_ARC_35_dag_dispatcher.py
# VERSION ID: 03

import pytest
from pathlib import Path
from unittest.mock import patch, MagicMock

import main
from tests.conftest import get_mock_config

def test_GLOBAL_ARC_35_dag_orchestration_success_in_memory(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-35] DAG Dispatcher Orchestration.
    Validates that `main.py` correctly iterates through `dag.execution_order`,
    resolves dynamic module imports, and executes them successfully.
    Runs 100% In-Memory by mocking the file system and module execution.
    """
    config = get_mock_config()
    config["global.export_parquet"] = False
    config["global.output_base_dir"] = tmp_path.as_posix()
    
    # We patch the core functions of main.py that interact with the physical disk
    with patch('main.CONFIG', config), \
         patch('main.freeze_run_artifacts') as mock_freeze, \
         patch('main.clean_temp_spill') as mock_clean, \
         patch('importlib.import_module') as mock_import:
         
        # Mock the dynamic executor module
        mock_exec_module = MagicMock()
        mock_import.return_value = mock_exec_module
        
        main.main()
        
        # 1. Assert Time Capsule and Temp Cleaning Tollgates are respected
        mock_freeze.assert_called_once()
        mock_clean.assert_called_once()
        
        # 2. Assert all DAG aliases configured in settings were dynamically imported
        exec_order = config["dag.execution_order"]
        assert mock_import.call_count == len(exec_order), "DAG Dispatcher did not import all expected executors."
        
        # 3. Assert the polymorphic 'run' method was called on each executor
        assert mock_exec_module.run.call_count == len(exec_order), "DAG Dispatcher failed to execute the 'run' method on the imported modules."

def test_GLOBAL_ARC_35_dag_fail_fast_on_executor_error(tmp_path: Path) -> None:
    """
    [GLOBAL-ARC-27] Strict Exception Bubbling via DAG.
    Validates that if ANY executor dynamically loaded by the DAG Dispatcher crashes,
    the exception violently bubbles up, halting the pipeline, while guaranteeing
    the temp memory spill is still cleaned.
    """
    config = get_mock_config()
    config["global.export_parquet"] = False
    config["global.output_base_dir"] = tmp_path.as_posix()
    
    with patch('main.CONFIG', config), \
         patch('main.freeze_run_artifacts'), \
         patch('main.clean_temp_spill') as mock_clean, \
         patch('importlib.import_module') as mock_import:
         
        mock_exec_module = MagicMock()
        # Simulate a fatal runtime error occurring inside one of the executors
        mock_exec_module.run.side_effect = ValueError("[GLOBAL-ARC-27] Simulated Executor Crash")
        mock_import.return_value = mock_exec_module
        
        # The Orchestrator must let the exception bubble up without swallowing it
        with pytest.raises(ValueError, match="Simulated Executor Crash"):
            main.main()
            
        # [GLOBAL-ARC-23] Assert resilience: Temp files must be cleaned even upon fatal crash
        mock_clean.assert_called_once()