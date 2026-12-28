"""Check the frozen bundle: versions, hashes and the 20 saved reference predictions."""
import joblib
import numpy as np
import pandas as pd
import sklearn

from season_engine import PRODUCTION, PROBS, XG, FrozenModel, verify_hashes


def main():
    assert sklearn.__version__ == "1.9.0" and joblib.__version__ == "1.5.3", "Use the pinned versions"
    hashes = verify_hashes()
    print(hashes.to_string(index=False))
    assert hashes.Match.all()
    want = pd.read_csv(PRODUCTION / "production_reference_predictions.csv")
    got = FrozenModel().predict(pd.read_csv(PRODUCTION / "production_reference_inputs.csv"))
    error = np.abs(got[XG + PROBS].to_numpy() - want[XG + PROBS].to_numpy()).max()
    print(f"Reference fixtures: {len(want)}, largest difference: {error:.2e}")
    assert error < 1e-8


if __name__ == "__main__":
    main()
