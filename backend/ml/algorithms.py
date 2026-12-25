"""The candidate algorithms behind one fit/predict interface. Every preprocessing statistic is learned in fit()."""
from __future__ import annotations

import os

import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from backend.core.config import ProcessConfig
from backend.ml.dataset import Snapshots
from backend.ml.keras_runtime import load_keras

SEED = 42
THREADS = max(1, (os.cpu_count() or 2) - 1)  # leave a core for the API
LABELS = {"ridge": "Ridge regression", "random_forest": "Random forest", "xgboost": "XGBoost", "catboost": "CatBoost", "lstm": "LSTM (Keras)"}


def make_model(algorithm: str, cfg: ProcessConfig):
    return LSTMModel(cfg) if algorithm == "lstm" else TabularModel(algorithm)


def _estimator(algorithm: str):
    if algorithm == "ridge":
        return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(), Ridge(alpha=50.0))
    if algorithm == "random_forest":
        return make_pipeline(SimpleImputer(strategy="median", keep_empty_features=True),
                             RandomForestRegressor(n_estimators=150, max_depth=12, min_samples_leaf=3, max_features=0.33,
                                                   n_jobs=THREADS, random_state=SEED))
    if algorithm == "xgboost":
        from xgboost import XGBRegressor
        return XGBRegressor(n_estimators=300, max_depth=4, learning_rate=0.05, subsample=0.8, colsample_bytree=0.5, min_child_weight=5,
                            reg_lambda=5.0, tree_method="hist", n_jobs=THREADS, random_state=SEED)
    if algorithm == "catboost":
        from catboost import CatBoostRegressor
        return CatBoostRegressor(iterations=350, depth=5, learning_rate=0.06, l2_leaf_reg=6, rsm=0.4, border_count=64, random_seed=SEED,
                                 thread_count=THREADS, verbose=False, allow_writing_files=False)
    raise ValueError(f"unknown algorithm {algorithm}")


class TabularModel:
    def __init__(self, algorithm: str):
        self.est = _estimator(algorithm)

    def fit(self, d: Snapshots, y: np.ndarray):
        self.est.fit(d.X, y)
        return self

    def predict(self, d: Snapshots) -> np.ndarray:
        return np.asarray(self.est.predict(d.X), float)


class LSTMModel:
    MASK = -99.0

    def __init__(self, cfg: ProcessConfig):
        self.epochs = cfg.training.lstm_epochs
        self.model = None

    def _build(self, shape):
        k = load_keras()
        m = k.Sequential([k.Input(shape), k.layers.Masking(self.MASK), k.layers.LSTM(24), k.layers.Dense(12, activation="relu"), k.layers.Dense(1)])
        m.compile(optimizer=k.optimizers.Adam(0.006), loss="mse")
        return m

    def _prep(self, S: np.ndarray) -> np.ndarray:
        unseen = np.isnan(S).all(axis=2)
        x = np.nan_to_num((S - self.mean) / self.std, nan=0.0)
        x[unseen] = self.MASK
        return x.astype("float32")

    def fit(self, d: Snapshots, y: np.ndarray):
        k = load_keras()
        k.utils.set_random_seed(SEED)
        flat = d.S.reshape(-1, d.S.shape[2])
        flat = flat[~np.isnan(flat).all(axis=1)]
        ok = np.isfinite(flat)
        n = np.maximum(ok.sum(axis=0), 1)  # a sensor that never reported gets mean 0 and spread 1
        self.mean = np.where(ok, flat, 0).sum(axis=0) / n
        std = np.sqrt((np.where(ok, flat - self.mean, 0) ** 2).sum(axis=0) / n)
        self.std = np.where(std > 1e-6, std, 1.0)
        self.y_mean, self.y_std = float(y.mean()), float(y.std() or 1.0)
        x, z = self._prep(d.S), ((y - self.y_mean) / self.y_std).astype("float32")
        # Early stopping watches the latest batches of the training window, never the evaluation batches.
        order = d.meta.batch_pk.drop_duplicates().to_numpy()
        held = d.meta.batch_pk.isin(order[-max(2, len(order) // 7):]).to_numpy()
        self.shape = x.shape[1:]
        self.model = self._build(self.shape)
        stop = k.callbacks.EarlyStopping(monitor="val_loss", patience=5, restore_best_weights=True)
        h = self.model.fit(x[~held], z[~held], validation_data=(x[held], z[held]), epochs=self.epochs, batch_size=64, verbose=0, callbacks=[stop])
        self.epochs_run = len(h.history["loss"])
        return self

    def predict_sequences(self, S: np.ndarray) -> np.ndarray:
        p = np.asarray(self.model.predict(self._prep(S), batch_size=512, verbose=0), float).ravel()
        return p * self.y_std + self.y_mean

    def predict(self, d: Snapshots) -> np.ndarray:
        return self.predict_sequences(d.S)

    # Saved as plain weight arrays, so a model file loads under whichever Keras backend works.
    def __getstate__(self):
        s = self.__dict__.copy()
        s["model"] = self.model.get_weights() if self.model is not None else None
        return s

    def __setstate__(self, s):
        weights = s.pop("model")
        self.__dict__.update(s)
        self.model = None
        if weights is not None:
            self.model = self._build(self.shape)
            self.model.set_weights(weights)
