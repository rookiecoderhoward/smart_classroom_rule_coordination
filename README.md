# smart_classroom_rule_coordination

A resource-aware semantic rule coordination system for a smart classroom, built on oneM2M (IN-CSE / MN-CSE / AE). Sensor observations are described with SOSA/RDF and evaluated by SPARQL rules inside a Semantic IPE. When several rules fire at once, the system builds a conflict graph and solves a knapsack problem with conflict graph (KCG) to pick the rule set with the highest total weight under the power limit, with safety rules as hard constraints. A Node-RED dashboard (IN-AE) is used to monitor and control the demo. An MIT App Inventor project is also included, but it was not used in the demo and has not been tested.

---

## 📁 Project Structure

```
.
├── ipe/
│   ├── semantic_ipe.py        # Semantic IPE (MN-AE): sense -> reason -> coordinate -> actuate
│   ├── semantics.py           # SOSA/RDF model and SPARQL ASK rule evaluation
│   ├── solver.py              # Conflict graph, exact KCG solver, adaptive weights, baselines
│   ├── rules.json             # Devices, sensors and rule profiles A / B
│   ├── onem2m.py              # Minimal oneM2M HTTP/JSON client
│   └── common.py              # Configuration and notification server
├── setup/
│   └── setup_cse.py           # Builds ACPs, AEs, containers and subscriptions
├── sim/
│   └── device_simulator.py    # Simulated sensors and actuators
├── node-red/
│   ├── flows.json             # IN-AE: web dashboard and REST API
│   └── settings.js            # Login protection for the Node-RED editor
├── app_inventor/
│   └── SmartClassroom.aia     # MIT App Inventor project
├── eval/
│   ├── benchmark.py           # FCFS / Static / Greedy / ILP-equivalent / Proposed
│   ├── ahp_priority.py        # AHP priority example (Chaki & Bouguettaya, 2021)
│   └── results/               # Benchmark output (.csv / .md)
├── tests/
│   ├── test_solver.py         # Unit tests (proposal examples, safety, anti-starvation)
│   └── e2e_test.py            # End-to-end and access-control tests
├── scripts/                   # start / stop / health-check scripts
├── config/
│   └── config.example.json    # CSE addresses and ports
├── plan_b/                    # Fallback: run the same demo on ACME CSE
└── requirements.txt           # Python dependencies
```

---

## 🚀 Usage

### 1. Install dependencies

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Java 8 + Eclipse OM2M 1.4 (IN-CSE on port 8080, MN-CSE on port 8282) and Node-RED are also required.

### 2. Start the oneM2M system

Start IN-CSE, then MN-CSE, and then run in two terminals:

```bash
sh scripts/start_nodered.sh   # terminal 1: Node-RED (prints the control token; editor login: admin / token)
sh scripts/start_demo.sh      # terminal 2: Semantic IPE, simulator, resource tree
```

### 3. Interact with the smart classroom

Open `http://<host>:1880/dashboard` or import `app_inventor/SmartClassroom.aia` into MIT App Inventor, enter the token, and trigger the scenarios.

```bash
python3 scripts/check.py                        # health check
python3 tests/e2e_test.py                       # end-to-end test
python3 -m unittest discover -s tests -p "test_*.py"   # unit tests
python3 eval/benchmark.py                       # comparison experiment
```

Use `.venv/bin/python` instead of `python3` for the commands above if you installed the dependencies in a virtual environment.

---

## 👤 Author

Developed by [蔡皓宇](https://github.com/rookiecoderhoward)

---

## 📄 License

This project is provided for academic and educational use only. You may extend or modify it freely.
