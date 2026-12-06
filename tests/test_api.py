from fastapi.testclient import TestClient

from bond_engine.api import app


client = TestClient(app)


def test_health_market_snapshot_and_browser_ui_are_available():
    health = client.get("/api/health")
    market = client.get("/api/market/latest")
    page = client.get("/")

    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert market.status_code == 200
    body = market.json()
    assert body["quote_semantics"].startswith("par yields")
    assert body["forecast"]["used_for_pricing"] is False
    assert page.status_code == 200
    assert "Bond Pricing" in page.text


def test_flat_yield_and_treasury_curve_price_requests():
    common = {
        "issue_date": "2024-01-02",
        "settlement_date": "2026-12-03",
        "maturity_date": "2029-01-02",
        "coupon_rate_percent": "4.25",
        "face_value": "1000000",
        "frequency": 2,
        "day_count": "ACT/ACT ICMA",
    }
    flat = client.post("/api/price", json={**common, "mode": "flat_yield", "yield_percent": "4.5"})
    curve = client.post("/api/price", json={**common, "mode": "treasury_curve"})

    assert flat.status_code == 200, flat.text
    assert curve.status_code == 200, curve.text
    assert flat.json()["mode"] == "flat_yield"
    assert curve.json()["mode"] == "treasury_curve"
    for response in (flat.json(), curve.json()):
        assert float(response["dirty_price"]) > 0
        assert abs(
            float(response["dirty_price"])
            - float(response["clean_price"])
            - float(response["accrued_interest"])
        ) < 1e-7


def test_invalid_request_and_curve_horizon_fail_with_validation_errors():
    bad_terms = client.post(
        "/api/price",
        json={
            "issue_date": "2024-01-02",
            "settlement_date": "2026-12-03",
            "maturity_date": "2029-01-02",
            "coupon_rate_percent": "4.25",
            "mode": "flat_yield",
        },
    )
    too_long = client.post(
        "/api/price",
        json={
            "issue_date": "2024-01-02",
            "settlement_date": "2026-12-03",
            "maturity_date": "2060-01-02",
            "coupon_rate_percent": "4.25",
            "mode": "treasury_curve",
        },
    )
    assert bad_terms.status_code == 422
    assert too_long.status_code == 422
    assert "curve horizon" in too_long.json()["detail"]


def test_elasticity_endpoint_uses_only_paired_caller_data():
    response = client.post(
        "/api/elasticity",
        json={
            "observations": [
                {"price": "1", "quantity": "100"},
                {"price": "2", "quantity": "50"},
                {"price": "4", "quantity": "25"},
            ]
        },
    )
    assert response.status_code == 200
    assert abs(float(response.json()["price_elasticity"]) + 1.0) < 1e-9
    assert response.json()["observations"] == 3
    assert "not causal" in response.json()["interpretation"]
