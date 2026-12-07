# A Dual-Core RTOS Scheduler Inference Framework
### Code for the paper "An Efficient Inference Framework for Scheduler Side-Channel Analysis in Multi-Core RTOS"

simulation/
- clean_data.py  `check the observer logs for observer preemption (and optionally delete the logs without it)`
> python simulation/clean_data.py [--delete]
- parsing.py  `create samples based on attacker’s view`
- simulator.py – `simulate the runtime under different settings`
> python simulation/simulator.py --all<br>
    python simulation/simulator.py --cohort random --scheduler EDF --variation 1
- task_configs.json `task sets with system loads (including the observer) of 0.92-0.97 (variation_3: 1.18)`
- task_configs_random.json `task sets with system loads (including the observer) of 1.10-1.20`

inference/
- runs.csv `the 309 runs of the evaluation (cohort, scheduler, variation, period group) and their fold (1-10)`
- processing.py `Data parsing and encoding utilities: observer trace (512 features) and attacker knowledge (19 features).`
- prediction.py `Predict the periods of the three critical tasks with five models (CA reservoir, MLP, SVR, Bayesian ridge, AIS), with and without knowledge, under the 10 folds; one prediction CSV per model and route, compatible with assessment.py`
> python inference/prediction.py<br>
    python inference/prediction.py --model svr --route with_knowledge
- assessment.py `Schedule reconstruction and evaluation (with-knowledge route): replay of the predicted periods against the SimSo trace`
> python inference/assessment.py<br>
    python inference/assessment.py --true_periods

am64x/
- Port of the scheduler-latency experiment to the TI SK-AM64 (AM6442)
  starter kit. Two lines:
  - `am64x/a53/` **(primary)** — dual Cortex-A53 running **FreeRTOS SMP**.
    One scheduler across two cache-coherent cores, which is the configuration
    the multi-core threat model actually needs. Adds task-migration
    observation; every record is attributed to the core that produced it.
  - `am64x/r5f/` (fallback) — single Cortex-R5F, closest analogue to the
    STM32WB55 capture.
- A53 line builds end-to-end with MCU+ SDK 11.01 (CCS `.out` and SBL-loadable
  signed appimage). R5F line compiles. `a53/captures/` holds the reports of the two valid captures.

### Quick start
```
pip install -r requirements.txt
python simulation/simulator.py --all       # 350 runs, about 150 MB of logs
python simulation/clean_data.py            # 309 runs with observer preemption = inference/runs.csv
python inference/prediction.py             # results/predictions_<model>_<route>.csv
python inference/assessment.py             # results/reconstruction_svr_with_knowledge.csv
```

### Note:
+ AM64 implementation is only needed for overhead measurement. The number will differ across different hardwares.
+ It is essential to run the simulation first: simulator.py stores the full SimSo logs in the **log_full** folder and the attacker's view in the **log_attacker** folder, which processing.py and assessment.py read.
+ The replay rounds the predicted periods to whole ms (at least 1 ms) and the known WCETs up to the 0.1 ms grid, releases all tasks at t = 0 with deadlines equal to periods, and is scored against the SimSo trace itself.
+ Seeds are fixed (NumPy and PyTorch, 42). The MLP was trained on a CUDA GPU; on another device its predictions can differ slightly.
