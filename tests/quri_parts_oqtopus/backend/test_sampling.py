# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#      http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import datetime as dt
import json
import time
from types import SimpleNamespace
from unittest.mock import mock_open, patch

import pytest
from oqtopus_client import OqtopusClient, OqtopusJobSpec
from oqtopus_client import OqtopusConfig as ClientConfig
from oqtopus_client import rest as client_models
from oqtopus_client.services.job_results import (
    OqtopusMultiManualJobResult,
    OqtopusSamplingJobResult,
)
from pytest_mock.plugin import MockerFixture
from quri_parts.backend import BackendError
from quri_parts.circuit import QuantumCircuit

from quri_parts_oqtopus.backend.config import OqtopusConfig
from quri_parts_oqtopus.backend.jobs.sampling import (
    OqtopusSamplingBackend,
)
from quri_parts_oqtopus.models.jobs.results.sampling import OqtopusSamplingResult
from quri_parts_oqtopus.models.jobs.sampling import (
    OqtopusSamplingJob,
)

config_file_data = """[default]
url=default_url
api_token=default_api_token

[test]
url=test_url
api_token=test_api_token

[option]
url=test_url
api_token=test_api_token
proxy=https://testproxy:port

[wrong]
url=test_url
"""

qasm_data = """OPENQASM 3;
include "stdgates.inc";
qubit[2] q;

h q[0];
cx q[0], q[1];"""

qasm_data_with_measure = """OPENQASM 3;
include "stdgates.inc";
qubit[2] q;
bit[2] c;

h q[0];
cx q[0], q[1];
c = measure q;"""

qasm_data2 = """OPENQASM 3;
include "stdgates.inc";
qubit[3] q;

h q[0];
cx q[0], q[1];
ry(0.1) q[2];"""

qasm_array_json = json.dumps({"qasm": [qasm_data, qasm_data2, qasm_data]})


def _to_result(
    *,
    status: str,
    job_type: str,
    program: list[str],
    result: dict[str, object],
    mitigation_details: dict[str, object] | None = None,
) -> OqtopusSamplingJobResult:
    result_cls = (
        OqtopusMultiManualJobResult
        if job_type == "multi_manual"
        else OqtopusSamplingJobResult
    )
    job_result: dict[str, object] = {"sampling": result}
    if mitigation_details is not None:
        job_result["mitigation_details"] = mitigation_details
    return result_cls(
        job_id="dummy_job_id",
        name="dummy_name",
        description="dummy_description",
        job_type=job_type,
        status=status,
        device_id="demmy_device_id",
        shots=1000,
        job_info={
            "program": program,
            "transpile_result": {
                "stats": '{"before": {"n_qubits": 2, "n_gates": 4, "n_gates_1q": 3, "n_gates_2q": 1, "depth": 4}, "after": {"n_qubits": 6, "n_gates": 4, "n_gates_1q": 3, "n_gates_2q": 1, "depth": 4}}',  # ruff: ignore[line-too-long]
                "transpiled_program": 'OPENQASM 3; include "stdgates.inc"; qubit[2] q; bit[2] c; rz(1.5707963267948932) q[0]; sx q[0]; rz(1.5707963267948966) q[0]; cx q[0], q[1]; c = measure q;',  # ruff: ignore[line-too-long]
                "virtual_physical_mapping": '{"0": 0, "1": 1}',
            },
            "result": job_result,
        },
        transpiler_info={
            "transpiler_lib": "qiskit",
            "transpiler_options": {"optimization_level": 2},
        },
        simulator_info={},
        mitigation_info={},
        execution_time=5.123,
        submitted_at=dt.datetime(2000, 1, 2, 3, 4, 1),  # ruff: ignore[call-datetime-without-tzinfo]
        ready_at=dt.datetime(2000, 1, 2, 3, 4, 2),  # ruff: ignore[call-datetime-without-tzinfo]
        running_at=dt.datetime(2000, 1, 2, 3, 4, 3),  # ruff: ignore[call-datetime-without-tzinfo]
        ended_at=dt.datetime(2000, 1, 2, 3, 4, 4),  # ruff: ignore[call-datetime-without-tzinfo]
        client=get_dummy_client(),
    )


def get_dummy_job(status: str = "succeeded") -> OqtopusSamplingJobResult:
    return _to_result(
        status=status,
        job_type="sampling",
        program=[
            'OPENQASM 3;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n\nh q[0];\ncx q[0], q[1];\nc = measure q;'  # ruff: ignore[line-too-long]
        ],
        result={"counts": {"00": 490, "01": 10, "10": 20, "11": 480}},
    )


def get_dummy_multimanual_job(
    status: str = "succeeded",
) -> OqtopusSamplingJobResult:
    return _to_result(
        status=status,
        job_type="multi_manual",
        program=[
            'OPENQASM 3;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n\nh q[0];\ncx q[0], q[1];\nc = measure q;',  # ruff: ignore[line-too-long]
            'OPENQASM 3;\ninclude "stdgates.inc";\nqubit[3] q;\nbit[3] c;\n\nh q[0];\ncx q[0], q[1];\nry(0.1) q[2];\nc = measure q;',  # ruff: ignore[line-too-long]
            'OPENQASM 3;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n\nh q[0];\ncx q[0], q[1];\nc = measure q;',  # ruff: ignore[line-too-long]
        ],
        result={
            "counts": {"0000": 490, "0001": 10, "0110": 20, "1111": 480},
            "divided_counts": {
                "0": {"00": 490, "01": 10, "10": 20, "11": 480},
                "1": {"00": 500, "01": 20, "11": 480},
            },
        },
    )


def get_dummy_config() -> OqtopusConfig:
    return OqtopusConfig("dummpy_url", "dummy_api_token")


def get_dummy_client() -> OqtopusClient:
    return OqtopusClient(ClientConfig(base_url="dummy_url", api_token="dummy_token"))  # ruff: ignore[hardcoded-password-argument]


class TestOqtopusSamplingResult:
    def test_init_error(self):
        # case: counts does not exist in result
        result_without_count = {
            "transpile_result": {
                "virtual_physical_mapping": {
                    "0": 0,
                    "1": 1,
                },
            },
        }
        with pytest.raises(ValueError, match="'counts' does not exist in result"):
            OqtopusSamplingResult(result_without_count)

    def test_counts(self):
        # Arrange
        result_dict = {
            "counts": {
                0: 6000,
                2: 4000,
            },
            "transpile_result": {
                "virtual_physical_mapping": {
                    "0": 0,
                    "1": 1,
                },
            },
        }
        result = OqtopusSamplingResult(result_dict)

        # Act
        actual = result.counts

        # Assert
        expected = {
            0: 6000,
            2: 4000,
        }
        assert actual == expected

    def test_repr(self):
        # Arrage
        result_dict = {
            "counts": {
                0: 6000,
                2: 4000,
            },
            "divided_counts": {
                "0": {
                    "0": 10000,
                },
                "1": {
                    "0": 6000,
                    "1": 4000,
                },
            },
        }
        result = OqtopusSamplingResult(result_dict)

        # Act
        actual = repr(result)

        # Assert
        expected = str(result_dict)
        assert actual == expected


class TestOqtopusSamplingJob:
    def test_init_error(self):
        # case: job is None
        with pytest.raises(ValueError, match="'job' should not be None"):
            OqtopusSamplingJob(job=None, client=get_dummy_client())  # type: ignore[arg-type]

        # case: client is None
        job_raw = get_dummy_job()
        with pytest.raises(ValueError, match="'client' should not be None"):
            OqtopusSamplingJob(job=job_raw, client=None)  # type: ignore[arg-type]

    def test_properties(self):
        # Arrange
        job_raw = get_dummy_job()
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())

        # Act & Assert
        assert job.job_id == "dummy_job_id"
        assert job.name == "dummy_name"
        assert job.description == "dummy_description"
        assert job.job_type == "sampling"
        assert job.status == "succeeded"
        assert job.device_id == "demmy_device_id"
        assert job.shots == 1000
        assert job.job_info["program"] == [
            'OPENQASM 3;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n\nh q[0];\ncx q[0], q[1];\nc = measure q;'  # ruff: ignore[line-too-long]
        ]
        assert (
            job.job_info["transpile_result"]["stats"]
            == '{"before": {"n_qubits": 2, "n_gates": 4, "n_gates_1q": 3, "n_gates_2q": 1, "depth": 4}, "after": {"n_qubits": 6, "n_gates": 4, "n_gates_1q": 3, "n_gates_2q": 1, "depth": 4}}'  # ruff: ignore[line-too-long]
        )
        assert (
            job.job_info["transpile_result"]["transpiled_program"]
            == 'OPENQASM 3; include "stdgates.inc"; qubit[2] q; bit[2] c; rz(1.5707963267948932) q[0]; sx q[0]; rz(1.5707963267948966) q[0]; cx q[0], q[1]; c = measure q;'  # ruff: ignore[line-too-long]
        )
        assert (
            job.job_info["transpile_result"]["virtual_physical_mapping"]
            == '{"0": 0, "1": 1}'
        )
        assert job.result().counts == {0: 490, 1: 10, 2: 20, 3: 480}
        assert job.transpiler_info == {
            "transpiler_lib": "qiskit",
            "transpiler_options": {"optimization_level": 2},
        }
        assert job.simulator_info == {}
        assert job.mitigation_info == {}
        assert job.execution_time == pytest.approx(5.123)
        assert job.submitted_at == dt.datetime(2000, 1, 2, 3, 4, 1)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.ready_at == dt.datetime(2000, 1, 2, 3, 4, 2)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.running_at == dt.datetime(2000, 1, 2, 3, 4, 3)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.ended_at == dt.datetime(2000, 1, 2, 3, 4, 4)  # ruff: ignore[call-datetime-without-tzinfo]

    def test_mitigation_details(self):
        mitigation_details = {
            "ro_error_mitigation": {
                "method": "local_readout_mitigation",
                "raw_counts": {"00": 90, "01": 10},
                "quasi_probabilities": {"00": 1.01, "01": -0.01},
                "expectation_values": None,
            }
        }
        job_raw = _to_result(
            status="succeeded",
            job_type="sampling",
            program=[qasm_data_with_measure],
            result={"counts": {"00": 100}},
            mitigation_details=mitigation_details,
        )
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())

        assert job.mitigation_details is not None
        assert json.loads(job.mitigation_details) == mitigation_details
        assert job.result().mitigation_details == job.mitigation_details

    @pytest.mark.parametrize("details", [None, '{"ro_error_mitigation": {}}'])
    def test_s3_mitigation_details(self, details: str | None):
        payload: dict[str, object] = {"sampling": {"counts": {"00": 100}}}
        if details is not None:
            payload["mitigation_details"] = details
        job_raw = OqtopusSamplingJobResult(
            job_id="sampling-rem",
            name="sampling-rem",
            job_type="sampling",
            status="succeeded",
            device_id="qulacs",
            shots=100,
            job_info=client_models.JobsJobInfo(
                input={"program": [qasm_data_with_measure]},
                result=client_models.JobsS3JobResult.from_dict(payload),
            ),
        )
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())

        result = job.result()
        assert result.counts == {0: 100}
        assert job.mitigation_details == details
        assert result.mitigation_details == details

    def test_refresh(self, mocker: MockerFixture):
        # Arrange
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            return_value=get_dummy_job(),
        )
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        job.refresh()

        # Assert
        assert job.status == "succeeded"

    def test_wait_for_completion(self, mocker: MockerFixture):
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            side_effect=[
                get_dummy_job("succeeded"),
                get_dummy_job("failed"),
                get_dummy_job("cancelled"),
            ],
        )

        # case1: status is "success"
        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        actual = job.wait_for_completion()

        # Assert
        assert actual is not None
        assert actual.status == "succeeded"

        # case2: status is "failure"
        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        actual = job.wait_for_completion()

        # Assert
        assert actual is not None
        assert actual.status == "failed"

        # case3: status is "cancelled"
        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        actual = job.wait_for_completion()

        # Assert
        assert actual is not None
        assert actual.status == "cancelled"

    def test_wait_for_completion__wait(self, mocker: MockerFixture):
        # Arrange
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            side_effect=[
                get_dummy_job("running"),
                get_dummy_job("succeeded"),
            ],
        )

        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        start_time = time.time()
        actual = job.wait_for_completion(wait=3.0)
        elapsed_time = time.time() - start_time

        # Assert
        assert actual is not None
        assert actual.status == "succeeded"
        assert elapsed_time >= 3.0

    def test_wait_for_completion__timeout(self, mocker: MockerFixture):
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            side_effect=[
                get_dummy_job("running"),
                get_dummy_job("running"),
                get_dummy_job("running"),
                get_dummy_job("running"),
                get_dummy_job("running"),
            ],
        )

        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        start_time = time.time()
        actual = job.wait_for_completion(timeout=10.0, wait=3.0)
        elapsed_time = time.time() - start_time

        # Assert
        assert actual is None
        assert elapsed_time >= 10.0

    def test_result(self, mocker: MockerFixture):
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            side_effect=[
                get_dummy_job("succeeded"),
                get_dummy_job("failed"),
                get_dummy_job("cancelled"),
            ],
        )

        # case1: status is "success"
        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        actual_result = job.result()

        # Assert
        assert actual_result.counts == {0: 490, 1: 10, 2: 20, 3: 480}

        # case2: status is "failure"
        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        actual_wfc = job.wait_for_completion()

        # Assert
        assert actual_wfc is not None

        # case3: status is "cancelled"
        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        actual_wfc = job.wait_for_completion()

        # Assert
        assert actual_wfc is not None

    def test_result__wait(self, mocker: MockerFixture):
        # Arrange
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            side_effect=[
                get_dummy_job("running"),
                get_dummy_job("succeeded"),
            ],
        )

        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act
        start_time = time.time()
        actual = job.result(wait=3.0)
        elapsed_time = time.time() - start_time

        # Assert
        assert actual.counts == {0: 490, 1: 10, 2: 20, 3: 480}
        assert elapsed_time >= 3.0

    def test_result__timeout(self, mocker: MockerFixture):
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            side_effect=[
                get_dummy_job("running"),
                get_dummy_job("running"),
                get_dummy_job("running"),
                get_dummy_job("running"),
                get_dummy_job("running"),
            ],
        )

        # Arrange
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())
        assert job.status == "running"

        # Act & Assert
        with pytest.raises(BackendError):
            job.result(timeout=10.0, wait=3.0)

    def test_cancel(self, mocker: MockerFixture):
        # Arrange
        mock_obj = mocker.patch(
            "oqtopus_client.OqtopusClient.cancel_job",
            return_value=None,
        )
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            return_value=get_dummy_job("cancelled"),
        )
        job_raw = get_dummy_job("running")
        job = OqtopusSamplingJob(job=job_raw, client=get_dummy_client())

        # Act
        job.cancel()

        # Assert
        mock_obj.assert_called_once_with("dummy_job_id")


class TestOqtopusConfig:
    def test_init_error(self):
        # case: counts does not exist in result
        result_dict = {}
        with pytest.raises(ValueError, match="'counts' does not exist in result"):
            OqtopusSamplingResult(result_dict)

    def test_from_file(self, mocker: MockerFixture):
        # Arrange
        mocker.patch("builtins.open", mock_open(read_data=config_file_data))

        # Act
        actual = OqtopusConfig.from_file()

        # Assert
        assert actual.url == "default_url"
        assert actual.api_token == "default_api_token"  # ruff: ignore[hardcoded-password-string]
        assert actual.proxy is None

    def test_from_file__section(self, mocker: MockerFixture):
        # Arrange
        mocker.patch("builtins.open", mock_open(read_data=config_file_data))

        # Act
        actual = OqtopusConfig.from_file(section="test")

        # Assert
        assert actual.url == "test_url"
        assert actual.api_token == "test_api_token"  # ruff: ignore[hardcoded-password-string]
        assert actual.proxy is None

    def test_from_file__optional(self, mocker: MockerFixture):
        # Arrange
        mocker.patch("builtins.open", mock_open(read_data=config_file_data))

        # Act
        actual = OqtopusConfig.from_file(section="option")

        # Assert
        assert actual.url == "test_url"
        assert actual.api_token == "test_api_token"  # ruff: ignore[hardcoded-password-string]
        assert actual.proxy == "https://testproxy:port"

    def test_from_file_sse_container(self):
        # Act
        with patch.dict("os.environ", {"OQTOPUS_ENV": "sse_container"}):
            actual = OqtopusConfig.from_file()

        # Assert
        assert actual.url == ""
        assert actual.api_token == ""
        assert actual.proxy is None

    def test_from_file__wrong(self, mocker: MockerFixture):
        # Arrange
        mocker.patch("builtins.open", mock_open(read_data=config_file_data))

        # case: section is not found
        # Act & Assert
        with pytest.raises(KeyError):
            OqtopusConfig.from_file(section="not found")

        # case: api_key is not found
        # Act & Assert
        with pytest.raises(KeyError):
            OqtopusConfig.from_file(section="wrong")

    def test_properties(self):
        # Act
        actual = OqtopusConfig("dummy_url", "dummy_api_token", "https://dummy:1234")

        # Assert
        assert actual.url == "dummy_url"
        assert actual.api_token == "dummy_api_token"  # ruff: ignore[hardcoded-password-string]
        assert actual.proxy == "https://dummy:1234"


class TestOqtopusSamplingBackend:
    def test_init__use_env(self, mocker: MockerFixture):
        # Arrange
        def mock_getenv(key: str, default: str | None = None) -> str | None:
            if key == "OQTOPUS_URL":
                return "dummy_url"
            if key == "OQTOPUS_API_TOKEN":
                return "dummy_api_token"
            if key == "OQTOPUS_PROXY":
                return "https://dummy:1234"
            return default

        mocker.patch("os.getenv", side_effect=mock_getenv)

        # Act
        backend = OqtopusSamplingBackend()

        # Assert
        assert backend._client.base_url == "dummy_url"  # ruff: ignore[private-member-access]
        assert backend._client._config.api_token == "dummy_api_token"  # ruff: ignore[hardcoded-password-string, private-member-access]
        assert backend._client._config.proxy == "https://dummy:1234"  # ruff: ignore[private-member-access]

    def test_init__explicit_config_uses_proxy_env_fallback(self, mocker: MockerFixture):
        # Arrange
        mocker.patch.dict("os.environ", {"OQTOPUS_PROXY": "https://env-proxy:1234"})

        # Act
        backend = OqtopusSamplingBackend(OqtopusConfig("dummy_url", "dummy_api_token"))

        # Assert
        assert backend._client._config.proxy == "https://env-proxy:1234"  # ruff: ignore[private-member-access]

    def test_init__explicit_config_proxy_takes_precedence(self, mocker: MockerFixture):
        # Arrange
        mocker.patch.dict("os.environ", {"OQTOPUS_PROXY": "https://env-proxy:1234"})

        # Act
        backend = OqtopusSamplingBackend(
            OqtopusConfig(
                "dummy_url",
                "dummy_api_token",
                "https://config-proxy:1234",
            )
        )

        # Assert
        assert backend._client._config.proxy == "https://config-proxy:1234"  # ruff: ignore[private-member-access]

    def test_init__without_proxy_keeps_none(self, mocker: MockerFixture):
        # Arrange
        mocker.patch.dict("os.environ", {}, clear=True)

        # Act
        backend = OqtopusSamplingBackend(OqtopusConfig("dummy_url", "dummy_api_token"))

        # Assert
        assert backend._client._config.proxy is None  # ruff: ignore[private-member-access]

    def test_submit_job_passes_env_proxy_to_storage(self, mocker: MockerFixture):
        # Arrange
        observed: dict[str, object] = {}
        mocker.patch.dict("os.environ", {"OQTOPUS_PROXY": "https://env-proxy:1234"})

        class FakeJobApi:
            def register_job_id(self, _request_timeout: float | None = None) -> str:
                return "register"

            def submit_job(
                self,
                _job_id: str,
                _request: object,
                _request_timeout: float | None = None,
            ) -> str:
                return "submit"

        def fake_initialize_rest_api(client: object) -> None:
            client._job_api = FakeJobApi()  # type: ignore[attr-defined]  # ruff: ignore[private-member-access]

        async def fake_call_rest(  # ruff: ignore[unused-async]
            _client: object, call: object
        ) -> object:
            if call == "register":
                return client_models.JobsRegisterJobResponse(
                    job_id="dummy_job_id",
                    presigned_url=client_models.JobsJobInfoUploadPresignedURL(
                        url="https://example.invalid/upload",
                        fields=client_models.JobsJobInfoUploadPresignedURLFields(
                            key="dummy_job_id/input.zip"
                        ),
                    ),
                )
            if call == "submit":
                return client_models.SuccessSuccessResponse(message="ok")
            raise AssertionError(call)

        async def fake_upload(  # ruff: ignore[unused-async]
            _presigned_url: client_models.JobsJobInfoUploadPresignedURL,
            _data: dict[str, object],
            *,
            timeout_s: int = 60,
            proxy: str | None = None,
        ) -> None:
            observed["timeout_s"] = timeout_s
            observed["proxy"] = proxy

        mocker.patch(
            "oqtopus_client.services.client._AsyncOqtopusClient._initialize_rest_api",
            new=fake_initialize_rest_api,
        )
        mocker.patch(
            "oqtopus_client.services.client._AsyncOqtopusClient._call_rest",
            new=fake_call_rest,
        )
        mocker.patch(
            "oqtopus_client.services.client.OqtopusStorage.upload",
            new=fake_upload,
        )
        backend = OqtopusSamplingBackend(OqtopusConfig("dummy_url", "dummy_api_token"))

        # Act
        backend._client.submit_job(  # ruff: ignore[private-member-access]
            OqtopusJobSpec.sampling(
                device_id="dummy_device_id",
                program="OPENQASM 3; qubit[1] q;",
            )
        )

        # Assert
        assert observed["proxy"] == "https://env-proxy:1234"

    def test_init__not_use_env(self, mocker: MockerFixture):
        # Arrange
        def mock_getenv(key: str, default: str | None = None) -> str | None:
            if key == "OQTOPUS_URL":
                return "dummy_url"
            # OQTOPUS_API_TOKEN isn't set
            # elif key == "OQTOPUS_API_TOKEN":
            #     return "dummy_api_token"
            if key == "OQTOPUS_PROXY":
                return "https://dummy:1234"
            return default

        mocker.patch("os.getenv", side_effect=mock_getenv)
        mocker.patch(
            "quri_parts_oqtopus.backend.OqtopusConfig.from_file",
            return_value=OqtopusConfig("fake_url", "fake_token", "https://fake_proxy"),
        )

        # Act
        backend = OqtopusSamplingBackend()

        # Assert
        assert backend._client.base_url == "fake_url"  # ruff: ignore[private-member-access]
        assert backend._client._config.api_token == "fake_token"  # ruff: ignore[hardcoded-password-string, private-member-access]
        assert backend._client._config.proxy == "https://fake_proxy"  # ruff: ignore[private-member-access]

    def test_sample(self, mocker: MockerFixture):
        # Arrange
        mock_obj = mocker.patch(
            "oqtopus_client.OqtopusClient.submit_job",
            return_value=SimpleNamespace(job_id="dummy_job_id"),
        )
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            return_value=get_dummy_job(),
        )
        backend = OqtopusSamplingBackend(get_dummy_config())

        circuit = QuantumCircuit(2)
        circuit.add_H_gate(0)
        circuit.add_CNOT_gate(0, 1)

        # Act
        job = backend.sample(
            circuit,
            device_id="dummy_device_id",
            shots=1000,
            name="dummy_name",
            description="dummy_description",
            transpiler_info={
                "transpiler_lib": "qiskit",
                "transpiler_options": {"optimization_level": 2},
            },
        )

        # Assert
        assert job.job_id == "dummy_job_id"
        assert job.name == "dummy_name"
        assert job.description == "dummy_description"
        assert job.job_type == "sampling"
        assert job.status == "succeeded"
        assert job.device_id == "demmy_device_id"
        assert job.shots == 1000
        assert job.job_info["program"] == [
            'OPENQASM 3;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n\nh q[0];\ncx q[0], q[1];\nc = measure q;'  # ruff: ignore[line-too-long]
        ]
        assert (
            job.job_info["transpile_result"]["transpiled_program"]
            == 'OPENQASM 3; include "stdgates.inc"; qubit[2] q; bit[2] c; rz(1.5707963267948932) q[0]; sx q[0]; rz(1.5707963267948966) q[0]; cx q[0], q[1]; c = measure q;'  # ruff: ignore[line-too-long]
        )
        assert job.result().counts == {0: 490, 1: 10, 2: 20, 3: 480}
        assert job.transpiler_info == {
            "transpiler_lib": "qiskit",
            "transpiler_options": {"optimization_level": 2},
        }
        assert job.simulator_info == {}
        assert job.mitigation_info == {}
        assert job.execution_time == pytest.approx(5.123)
        assert job.submitted_at == dt.datetime(2000, 1, 2, 3, 4, 1)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.ready_at == dt.datetime(2000, 1, 2, 3, 4, 2)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.running_at == dt.datetime(2000, 1, 2, 3, 4, 3)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.ended_at == dt.datetime(2000, 1, 2, 3, 4, 4)  # ruff: ignore[call-datetime-without-tzinfo]
        mock_obj.assert_called_once()

    def test_sample_circuit_array(self, mocker: MockerFixture):
        # Arrange
        mock_obj = mocker.patch(
            "oqtopus_client.OqtopusClient.submit_job",
            return_value=SimpleNamespace(job_id="dummy_job_id"),
        )
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            return_value=get_dummy_multimanual_job(),
        )
        backend = OqtopusSamplingBackend(get_dummy_config())

        circuit = QuantumCircuit(2)
        circuit.add_H_gate(0)
        circuit.add_CNOT_gate(0, 1)

        circuit2 = QuantumCircuit(3)
        circuit2.add_H_gate(0)
        circuit2.add_CNOT_gate(0, 1)
        circuit2.add_RY_gate(2, 0.1)

        # Act
        job = backend.sample(
            [circuit, circuit2, circuit],
            device_id="dummy_device_id",
            shots=1000,
            name="dummy_name",
            description="dummy_description",
            transpiler_info={
                "transpiler_lib": "qiskit",
                "transpiler_options": {"optimization_level": 2},
            },
        )

        # Assert
        assert job.job_id == "dummy_job_id"
        mock_obj.assert_called_once()
        assert job.result().counts == {0: 490, 1: 10, 6: 20, 15: 480}
        assert job.result().divided_counts == {
            0: {0: 490, 1: 10, 2: 20, 3: 480},
            1: {0: 500, 1: 20, 3: 480},
        }

    def test_sample_qasm(self, mocker: MockerFixture):
        # Arrange
        mock_obj = mocker.patch(
            "oqtopus_client.OqtopusClient.submit_job",
            return_value=SimpleNamespace(job_id="dummy_job_id"),
        )
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            return_value=get_dummy_job(),
        )
        backend = OqtopusSamplingBackend(get_dummy_config())

        # Act
        job = backend.sample_qasm(
            qasm_data_with_measure,
            device_id="dummy_device_id",
            shots=1000,
            name="dummy_name",
            description="dummy_description",
            transpiler_info={
                "transpiler_lib": "qiskit",
                "transpiler_options": {"optimization_level": 2},
            },
        )

        # Assert
        assert job.job_id == "dummy_job_id"
        mock_obj.assert_called_once()

    def test_sample_qasm_sse_container(self, mocker: MockerFixture):
        mocker.patch(
            "oqtopus_client.OqtopusClient.run_job",
            return_value=get_dummy_job(),
        )

        # Act
        with patch.dict("os.environ", {"OQTOPUS_ENV": "sse_container"}):
            backend = OqtopusSamplingBackend()
            job = backend.sample_qasm(
                qasm_data_with_measure,
                device_id="dummy_device_id",
                shots=1000,
                name="dummy_name",
                description="dummy_description",
                transpiler_info={
                    "transpiler_lib": "qiskit",
                    "transpiler_options": {"optimization_level": 2},
                },
            )

        # Assert
        assert job.job_id == "dummy_job_id"

    def test_retrieve_job(self, mocker: MockerFixture):
        # Arrange
        mocker.patch(
            "oqtopus_client.OqtopusClient.get_job",
            return_value=get_dummy_job(),
        )
        backend = OqtopusSamplingBackend(get_dummy_config())

        # Act
        job = backend.retrieve_job("dummy_job_id")

        # Assert
        assert type(job) is OqtopusSamplingJob
        assert job.job_id == "dummy_job_id"
        assert job.name == "dummy_name"
        assert job.description == "dummy_description"
        assert job.job_type == "sampling"
        assert job.status == "succeeded"
        assert job.device_id == "demmy_device_id"
        assert job.shots == 1000
        assert job.job_info["program"] == [
            'OPENQASM 3;\ninclude "stdgates.inc";\nqubit[2] q;\nbit[2] c;\n\nh q[0];\ncx q[0], q[1];\nc = measure q;'  # ruff: ignore[line-too-long]
        ]
        assert (
            job.job_info["transpile_result"]["stats"]
            == '{"before": {"n_qubits": 2, "n_gates": 4, "n_gates_1q": 3, "n_gates_2q": 1, "depth": 4}, "after": {"n_qubits": 6, "n_gates": 4, "n_gates_1q": 3, "n_gates_2q": 1, "depth": 4}}'  # ruff: ignore[line-too-long]
        )
        assert (
            job.job_info["transpile_result"]["transpiled_program"]
            == 'OPENQASM 3; include "stdgates.inc"; qubit[2] q; bit[2] c; rz(1.5707963267948932) q[0]; sx q[0]; rz(1.5707963267948966) q[0]; cx q[0], q[1]; c = measure q;'  # ruff: ignore[line-too-long]
        )
        assert (
            job.job_info["transpile_result"]["virtual_physical_mapping"]
            == '{"0": 0, "1": 1}'
        )
        assert job.result().counts == {0: 490, 1: 10, 2: 20, 3: 480}
        assert job.transpiler_info == {
            "transpiler_lib": "qiskit",
            "transpiler_options": {"optimization_level": 2},
        }
        assert job.simulator_info == {}
        assert job.mitigation_info == {}
        assert job.execution_time == pytest.approx(5.123)
        assert job.submitted_at == dt.datetime(2000, 1, 2, 3, 4, 1)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.ready_at == dt.datetime(2000, 1, 2, 3, 4, 2)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.running_at == dt.datetime(2000, 1, 2, 3, 4, 3)  # ruff: ignore[call-datetime-without-tzinfo]
        assert job.ended_at == dt.datetime(2000, 1, 2, 3, 4, 4)  # ruff: ignore[call-datetime-without-tzinfo]
