"""Default master data, seeded from the Workshop Activity Time Register
and the project proposal deck. Anything not confirmed is listed under
``assumptions`` so it is visible in the app and easy to correct."""
import copy

ITEM_ACTIVITIES = ("technical_inspection", "additional_quality_checks")
DEFAULT_ORDER = [
    "technical_inspection", "additional_quality_checks", "make_up",
    "torquing", "pressure_test", "final_verification",
]

DEFAULT_CONFIG = {
    "start_datetime": "2026-11-25T08:00",
    "random_seed": 1,
    "calendar": {
        "working_days": [0, 1, 2, 3, 4],
        "shifts": [{"name": "Day shift", "start": "08:00", "end": "17:00"}],
        "breaks": [
            {"name": "Tea", "start": "09:00", "end": "09:15"},
            {"name": "Lunch", "start": "12:00", "end": "13:30"},
        ],
        "non_working_dates": [],
    },
    "resources": {
        "inspection_pool": {"name": "Inspection / verification pool", "capacity": 4},
        "make_up_stands": {"name": "Make-up stands", "capacity": 4},
        "make_up_personnel": {"name": "Make-up personnel", "capacity": 6},
        "bucking_machines": {"name": "Bucking machines", "capacity": 2},
        "pressure_test_bays": {"name": "Pressure-test bays", "capacity": 4},
        "pressure_test_operators": {"name": "Certified pressure-test operators", "capacity": 3},
    },
    "activity_order": DEFAULT_ORDER,
    # activities every assembly route must contain (Torquing and Additional Checks stay optional)
    "mandatory_activities": ["technical_inspection", "make_up", "pressure_test", "final_verification"],
    "activities": {
        "technical_inspection": {
            "name": "Technical Inspection", "level": "item",
            "groups": {"1": 3, "2": 5, "3": 8},
            "resources": {"inspection_pool": 1},
        },
        "additional_quality_checks": {
            "name": "Additional Quality Checks", "level": "item",
            "groups": {},  # minutes come from the tool's additional_check
            "resources": {"inspection_pool": 1},
        },
        "make_up": {
            "name": "Make-up", "level": "assembly",
            "groups": {"1": 8, "2": 15, "3": 25},
            "resources": {"make_up_stands": 1, "make_up_personnel": 2},
        },
        "torquing": {
            "name": "Torquing", "level": "assembly",
            "groups": {"1": 5, "2": 10, "3": 15},
            "resources": {"bucking_machines": 1},
        },
        "pressure_test": {
            "name": "Pressure Test", "level": "assembly",
            "groups": {"1": 45, "2": 60, "3": 90},
            "resources": {"pressure_test_bays": 1, "pressure_test_operators": 1},
        },
        "final_verification": {
            "name": "Final Verification", "level": "assembly",
            "groups": {"1": 5, "2": 7, "3": 12},
            "resources": {"inspection_pool": 2},
        },
    },
    "pressure_test_failure": {"probability": 0.0, "replacement_minutes": 240, "max_retests": 3,
                              "replacement_uses_working_time": False},
    "assumptions": [
        "All activity times come from the Workshop Activity Time Register.",
        "Make-up stands (4) and make-up personnel (6, two per make-up) are placeholders: the deck says capacity is to be confirmed.",
        "Torquing uses one bucking machine and no extra personnel; Final Verification uses two members of the shared inspection pool.",
        "Additional Quality Checks use one member of the shared inspection pool (placeholder).",
        "Pressure-test failure probability is 0 by default; set it, or force failures per assembly on a job, to model retests.",
        "Replacement time after a failed pressure test (240 min, elapsed clock time unless switched to working time) is a placeholder.",
        "Required in every assembly route: Technical Inspection, Make-up, Pressure Test and Final Verification (change under Activity Configuration).",
    ],
}

_G1 = {"make_up": "1", "torquing": "1", "pressure_test": "1", "final_verification": "1"}
_G2 = {"make_up": "2", "torquing": "2", "pressure_test": "2", "final_verification": "2"}
_G3 = {"make_up": "3", "torquing": "3", "pressure_test": "3", "final_verification": "3"}

_FULL = ["technical_inspection", "additional_quality_checks", "make_up",
         "torquing", "pressure_test", "final_verification"]
_NO_TORQUE = [k for k in _FULL if k != "torquing"]


def _tool(tid, name, group, check=None):
    return {"id": tid, "name": name, "inspection_group": group, "additional_check": check}


DEFAULT_TOOLS = [
    _tool("pup_joint", "Pup joint", "1"),
    _tool("flow_coupling", "Flow coupling", "1"),
    _tool("crossover", "Crossover", "1"),
    _tool("nipple", "Nipple", "1"),
    _tool("seal_unit", "Seal unit", "1"),
    _tool("self_aligning_guide_shoe", "Self aligning guide shoe", "1"),
    _tool("no_go_locator", "No go locator", "1"),
    _tool("solid_gauge_mandrel", "Solid gauge mandrel", "2"),
    _tool("safety_valve", "Safety valve", "2",
          {"name": "Function test", "minutes": 20, "placeholder": True}),
    _tool("gas_lift_mandrel", "Gas lift mandrel", "2"),
    _tool("adjustable_union", "Adjustable union", "2"),
    _tool("sliding_sleeve", "Sliding sleeve", "2"),
    _tool("mrp_packer", "MRP packer", "2"),
    _tool("dual_packer", "Dual packer", "3"),
]


def _c(*pairs):
    return [{"tool_id": t, "quantity": q} for t, q in pairs]


def _tpl(tid, name, components, groups, route=None, assumptions=None):
    return {
        "id": tid, "name": name, "standard": True,
        "components": components, "route": list(route or _FULL),
        "groups": dict(groups), "assumptions": assumptions or [],
    }


_COMPONENTS_ASSUMED = "Component list is an assumption; confirm against the tool register."

DEFAULT_ASSEMBLIES = {a["id"]: a for a in [
    _tpl("nipple_assembly", "Nipple assembly",
         _c(("pup_joint", 2), ("nipple", 1)), _G1, assumptions=[_COMPONENTS_ASSUMED]),
    _tpl("sliding_sleeve_assembly", "Sliding sleeve assembly",
         _c(("pup_joint", 2), ("sliding_sleeve", 1)), _G1, assumptions=[_COMPONENTS_ASSUMED]),
    _tpl("glm_assembly", "GLM assembly",
         _c(("pup_joint", 2), ("gas_lift_mandrel", 1)), _G1),
    _tpl("adjustable_union_assembly", "Adjustable union assembly",
         _c(("pup_joint", 2), ("adjustable_union", 1)), _G1,
         assumptions=[_COMPONENTS_ASSUMED,
                      "Pressure Test Group 1 is an assumption: the register does not list this assembly for Pressure Test."]),
    _tpl("safety_valve_assembly", "Safety valve assembly",
         _c(("pup_joint", 2), ("flow_coupling", 2), ("safety_valve", 1)), _G2),
    _tpl("seal_unit_sags", "Seal unit + SAGS",
         _c(("seal_unit", 1), ("self_aligning_guide_shoe", 1), ("no_go_locator", 1)),
         {"make_up": "2", "pressure_test": "2", "final_verification": "2"}, _NO_TORQUE,
         assumptions=[_COMPONENTS_ASSUMED, "Cannot be torqued (no Torquing group in the register)."]),
    _tpl("mrp_packer_assembly", "MRP packer assembly",
         _c(("pup_joint", 2), ("mrp_packer", 1)), _G2, assumptions=[_COMPONENTS_ASSUMED]),
    _tpl("dual_packer_assembly", "Dual packer assembly",
         _c(("pup_joint", 2), ("dual_packer", 1)), _G3, assumptions=[_COMPONENTS_ASSUMED]),
]}

SAMPLE_JOB = {
    "job_id": "EKULAMA-SAMPLE", "well_name": "Ekulama (sample)",
    "load_out_date": "2026-12-10", "handover_date": "2026-12-08",
    "assemblies": [
        {"template_id": "safety_valve_assembly", "quantity": 2},
        {"template_id": "dual_packer_assembly", "quantity": 1},
        {"template_id": "adjustable_union_assembly", "quantity": 1},
        {"template_id": "glm_assembly", "quantity": 3},
    ],
}


def default_config():
    return copy.deepcopy(DEFAULT_CONFIG)


def default_tools():
    return copy.deepcopy(DEFAULT_TOOLS)


def default_assemblies():
    return copy.deepcopy(DEFAULT_ASSEMBLIES)
