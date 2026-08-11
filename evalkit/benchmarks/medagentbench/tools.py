"""FHIR operations for MedAgentBench, in both interaction modes.

Upstream ships the operation list as `data/medagentbench/funcs_v1.json` and injects it
into the prompt as raw JSON; the agent replies with literal `GET url?...` /
`POST url\\n{json}` / `FINISH([...])` text. That is the **official** protocol and the
default here (`interaction_mode: text`).

`interaction_mode: tools` converts the same nine operations into Claude tool-use schemas.
It usually scores better because it removes URL/JSON formatting failures, but it is *not*
the protocol published numbers were produced under. Run it as a separate condition.

The nine operations (from funcs_v1.json, retrieved 2026-08-09):
  GET  Condition | Observation (labs) | Observation (vitals) | MedicationRequest
       | Procedure | Patient
  POST Observation (vitals) | MedicationRequest | ServiceRequest
"""

from __future__ import annotations

import json
from pathlib import Path

# ---------------------------------------------------------------- text mode

FUNCS_FILENAME = "funcs_v1.json"


def load_funcs(path: str | Path) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- tool mode

_GET_TOOLS = [
    (
        "get_condition",
        "Condition",
        "Search a patient's problem list (conditions).",
        {"patient": "Patient FHIR ID.", "category": 'Always "problem-list-item".'},
        ["patient"],
    ),
    (
        "get_lab_observation",
        "Observation",
        "Search lab results (component-level Observation data).",
        {
            "patient": "Patient FHIR ID.",
            "code": "The observation identifier (base name), e.g. a LOINC code.",
            "date": "Date the specimen was obtained.",
        },
        ["patient", "code"],
    ),
    (
        "get_vitals_observation",
        "Observation",
        "Search vital-sign observations from the patient's flowsheets.",
        {
            "patient": "Patient FHIR ID.",
            "category": 'Use "vital-signs".',
            "date": "Date range for when the observation was taken.",
        },
        ["patient", "category"],
    ),
    (
        "get_medication_request",
        "MedicationRequest",
        "Search signed medication orders for a patient.",
        {
            "patient": "Patient FHIR ID.",
            "category": "Inpatient | Outpatient | Community | Discharge.",
            "date": "Medication administration date.",
        },
        ["patient"],
    ),
    (
        "get_procedure",
        "Procedure",
        "Search completed procedures for a patient.",
        {
            "patient": "Patient FHIR ID.",
            "date": "Date or period the procedure was performed.",
            "code": "External CPT code.",
        },
        ["patient", "date"],
    ),
    (
        "get_patient",
        "Patient",
        "Search for patients by demographics and retrieve demographic information.",
        {
            "identifier": "The patient's identifier.",
            "family": "Family (last) name.",
            "given": "Given name.",
            "birthdate": "Date of birth, YYYY-MM-DD.",
            "gender": "Legal sex.",
            "name": "Any part of the name.",
            "address-postalcode": "Postal code of the home address.",
        },
        [],
    ),
]

_POST_TOOLS = [
    (
        "create_vitals_observation",
        "Observation",
        "File a vital-sign / flowsheet Observation for a patient.",
        ["resourceType", "category", "code", "effectiveDateTime", "status", "valueString", "subject"],
    ),
    (
        "create_medication_request",
        "MedicationRequest",
        "Create a medication order for a patient.",
        ["resourceType", "medicationCodeableConcept", "authoredOn", "dosageInstruction", "status", "intent", "subject"],
    ),
    (
        "create_service_request",
        "ServiceRequest",
        "Create a service request (order) for a patient.",
        ["resourceType", "code", "authoredOn", "status", "intent", "priority", "subject"],
    ),
]

_RESOURCE_BY_TOOL = {name: res for name, res, *_ in _GET_TOOLS}
_RESOURCE_BY_TOOL.update({name: res for name, res, *_ in _POST_TOOLS})
_METHOD_BY_TOOL = {name: "GET" for name, *_ in _GET_TOOLS}
_METHOD_BY_TOOL.update({name: "POST" for name, *_ in _POST_TOOLS})


def claude_tool_schemas() -> list[dict]:
    """Anthropic tool-use schemas for the nine FHIR operations, plus `finish`."""
    tools: list[dict] = []
    for name, _resource, desc, params, required in _GET_TOOLS:
        tools.append(
            {
                "name": name,
                "description": desc,
                "input_schema": {
                    "type": "object",
                    "properties": {k: {"type": "string", "description": v} for k, v in params.items()},
                    "required": list(required),
                },
            }
        )
    for name, resource, desc, required in _POST_TOOLS:
        tools.append(
            {
                "name": name,
                "description": (
                    f"{desc} Provide the complete FHIR {resource} resource as `payload`; "
                    f"required fields: {', '.join(required)}."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "payload": {
                            "type": "object",
                            "description": f"The full FHIR {resource} resource body to POST.",
                        }
                    },
                    "required": ["payload"],
                },
            }
        )
    tools.append(
        {
            "name": "finish",
            "description": (
                "Call when every question is answered and every requested task is done. "
                "Pass the answers as a JSON list, in the order asked. Pass an empty list if "
                "the task only required creating orders."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "answers": {"type": "array", "items": {}, "description": "Answers, in order."}
                },
                "required": ["answers"],
            },
        }
    )
    return tools


def build_request(api_base: str, tool_name: str, tool_input: dict) -> tuple[str, str, dict | None]:
    """Map a tool call to (method, url, payload) against the FHIR API base."""
    if tool_name not in _METHOD_BY_TOOL:
        raise ValueError(f"unknown tool '{tool_name}'")
    base = api_base if api_base.endswith("/") else api_base + "/"
    resource = _RESOURCE_BY_TOOL[tool_name]
    method = _METHOD_BY_TOOL[tool_name]

    if method == "GET":
        params = {k: v for k, v in (tool_input or {}).items() if v not in (None, "")}
        query = "&".join(f"{k}={v}" for k, v in params.items())
        return "GET", f"{base}{resource}?{query}" if query else f"{base}{resource}", None

    payload = (tool_input or {}).get("payload") or {}
    payload.setdefault("resourceType", resource)
    return "POST", f"{base}{resource}", payload
