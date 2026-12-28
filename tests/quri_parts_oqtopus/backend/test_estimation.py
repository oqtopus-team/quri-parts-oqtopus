import json

import pytest
from oqtopus_client import OqtopusClient
from oqtopus_client import OqtopusConfig as ClientConfig
from oqtopus_client import rest as client_models
from oqtopus_client.services.job_results import OqtopusEstimationJobResult

from quri_parts_oqtopus.models.jobs.estimation import OqtopusEstimationJob


@pytest.mark.parametrize("include_details", [True, False])
def test_estimation_result_keeps_mitigation_details(*, include_details: bool):
    mitigation_details = {
        "ro_error_mitigation": {
            "method": "local_readout_mitigation",
            "raw_counts": None,
            "quasi_probabilities": None,
            "expectation_values": [
                {
                    "pauli": "X 0 X 1",
                    "coefficient": 1.5,
                    "before_expectation_value": 0.8,
                    "after_expectation_value": 1.0,
                    "standard_deviation_upper_bound": 0.04,
                }
            ],
        }
    }
    payload: dict[str, object] = {"estimation": {"exp_value": 1.0, "stds": 0.1}}
    if include_details:
        payload["mitigation_details"] = mitigation_details
    job_raw = OqtopusEstimationJobResult(
        job_id="estimation-rem",
        name="estimation-rem",
        job_type="estimation",
        status="succeeded",
        device_id="qulacs",
        shots=100,
        job_info=client_models.JobsJobInfo(
            input={"program": ["OPENQASM 3;"]},
            result=client_models.JobsS3JobResult.from_dict(payload),
        ),
    )
    client = OqtopusClient(
        ClientConfig(base_url="dummy_url", api_token="dummy_token")  # ruff: ignore[hardcoded-password-argument]
    )
    job = OqtopusEstimationJob(job=job_raw, client=client)

    result = job.result()
    assert result.exp_value == pytest.approx(1.0)
    assert result.stds == pytest.approx(0.1)
    assert result.mitigation_details == job.mitigation_details
    if include_details:
        assert result.mitigation_details is not None
        assert json.loads(result.mitigation_details) == mitigation_details
    else:
        assert result.mitigation_details is None
