@echo off
cd /d C:\hive-work\cmp
set PYTHONPATH=C:\hive-work\cmp\src
set HIVE_REAL_DOCKER=1
echo START %DATE% %TIME% > C:\hive-work\cmp\build\campaign-5d\ops\targeted-c5dh17.log
python -m pytest tests/test_contract_upgrade.py tests/test_p_site_planner.py tests/test_release_pair_plan.py tests/test_goal_runner.py tests/test_maintenance.py tests/test_supervisor.py tests/test_improve_qualification.py tests/test_improve_prompt.py tests/test_capability_admission.py tests/test_discovery.py tests/test_runtime_profile.py tests/test_p_site.py tests/test_site_pack.py tests/test_sealed_final.py tests/test_sealed_acceptance.py tests/test_contract_v2.py tests/test_authored_derived_env.py tests/test_operator_authored.py tests/test_p_improve.py tests/test_p_model.py tests/test_usage_ledger.py tests/test_change_impact_route.py tests/test_gap_acquisition.py tests/test_g3_planner.py tests/test_p_planner.py tests/test_p_dev_split.py -q -p no:cacheprovider --basetemp C:/hive-work/tmp/tgt5 >> C:\hive-work\cmp\build\campaign-5d\ops\targeted-c5dh17.log 2>&1
echo EXIT %ERRORLEVEL% %DATE% %TIME% >> C:\hive-work\cmp\build\campaign-5d\ops\targeted-c5dh17.log
