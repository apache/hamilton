# Licensed to the Apache Software Foundation (ASF) under one
# or more contributor license agreements.  See the NOTICE file
# distributed with this work for additional information
# regarding copyright ownership.  The ASF licenses this file
# to you under the Apache License, Version 2.0 (the
# "License"); you may not use this file except in compliance
# with the License.  You may obtain a copy of the License at
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing,
# software distributed under the License is distributed on an
# "AS IS" BASIS, WITHOUT WARRANTIES OR CONDITIONS OF ANY
# KIND, either express or implied.  See the License for the
# specific language governing permissions and limitations
# under the License.

import pathlib

import lightgbm
import numpy as np
import pytest

from hamilton.io.utils import FILE_METADATA
from hamilton.plugins.lightgbm_extensions import LightGBMFileReader, LightGBMFileWriter


def fitted_lightgbm_model() -> lightgbm.LGBMModel:
    model = lightgbm.LGBMRegressor()
    model.fit([[0], [1]], [0, 1])
    return model


def fitted_lightgbm_booster() -> lightgbm.Booster:
    train = lightgbm.Dataset(np.asarray([[0], [1], [0], [1], [1]]), label=[0, 0, 0, 0, 0])
    booster = lightgbm.train({"objective": "regression"}, train, 1)
    return booster


def fitted_lightgbm_cvbooster() -> lightgbm.CVBooster:
    train = lightgbm.Dataset(np.asarray([[0], [1], [0], [1], [1]]), label=[0, 0, 0, 0, 0])
    results = lightgbm.cv({"objective": "regression"}, train, 1, return_cvbooster=True)
    return results["cvbooster"]


@pytest.mark.parametrize(
    "fitted_lightgbm",
    [fitted_lightgbm_model(), fitted_lightgbm_booster(), fitted_lightgbm_cvbooster()],
)
def test_lightgbm_file_writer(
    fitted_lightgbm: lightgbm.LGBMModel | lightgbm.Booster | lightgbm.CVBooster,
    tmp_path: pathlib.Path,
) -> None:
    model_path = tmp_path / "model.lgbm"
    writer = LightGBMFileWriter(path=model_path)

    metadata = writer.save_data(fitted_lightgbm)

    assert model_path.exists()
    assert metadata[FILE_METADATA]["path"] == str(model_path)


@pytest.mark.parametrize(
    "fitted_lightgbm",
    [fitted_lightgbm_booster(), fitted_lightgbm_cvbooster()],
)
def test_lightgbm_file_reader(
    fitted_lightgbm: lightgbm.Booster | lightgbm.CVBooster,
    tmp_path: pathlib.Path,
) -> None:
    model_path = tmp_path / "model.lgbm"
    fitted_lightgbm.save_model(filename=model_path)
    reader = LightGBMFileReader(path=model_path)

    assert LightGBMFileReader.applies_to(type(fitted_lightgbm))
    model, metadata = reader.load_data(type(fitted_lightgbm))

    if isinstance(model, lightgbm.Booster):
        assert model.num_trees() > 0
    else:
        assert len(model.boosters) > 0
    assert metadata[FILE_METADATA]["path"] == str(model_path)


def test_lightgbm_model_is_loaded_as_a_booster(tmp_path: pathlib.Path) -> None:
    model_path = tmp_path / "model.lgbm"
    fitted = fitted_lightgbm_model()
    LightGBMFileWriter(path=model_path).save_data(fitted)

    booster, _ = LightGBMFileReader(path=model_path).load_data(lightgbm.Booster)

    np.testing.assert_allclose(booster.predict([[0], [1]]), fitted.predict([[0], [1]]))


@pytest.mark.parametrize("type_", [lightgbm.LGBMModel, lightgbm.LGBMRegressor])
def test_lightgbm_file_reader_rejects_lgbm_model(type_: type, tmp_path: pathlib.Path) -> None:
    model_path = tmp_path / "model.lgbm"
    LightGBMFileWriter(path=model_path).save_data(fitted_lightgbm_model())

    # the loaded model would not be fitted
    assert not LightGBMFileReader.applies_to(type_)
    with pytest.raises(TypeError, match="Load it as a lightgbm.Booster"):
        LightGBMFileReader(path=model_path).load_data(type_)
