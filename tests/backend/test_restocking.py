"""
Tests for restocking API endpoints.
"""
import pytest

import main


@pytest.fixture(autouse=True)
def clear_restocking_orders():
    """Submitted orders live in module-level memory; isolate each test from the others."""
    main.restocking_orders.clear()
    yield
    main.restocking_orders.clear()


class TestRestockingRecommendations:
    """Test suite for the restocking recommendation endpoint."""

    def test_recommendations_structure(self, client):
        """Test the response shape for a typical budget."""
        response = client.get("/api/restocking/recommendations?budget=100000")
        assert response.status_code == 200

        data = response.json()
        assert data["budget"] == 100000
        assert isinstance(data["items"], list)
        assert len(data["items"]) > 0

        for field in ["sku", "name", "category", "trend", "forecasted_demand", "quantity_on_hand",
                      "shortfall", "recommended_quantity", "unit_cost", "total_cost", "lead_time_days"]:
            assert field in data["items"][0]

    def test_recommendations_never_exceed_budget(self, client):
        """Test that the total cost stays within the budget for several budgets."""
        for budget in [0, 500, 5000, 50000, 100000, 250000, 500000]:
            data = client.get(f"/api/restocking/recommendations?budget={budget}").json()
            assert data["total_cost"] <= budget
            assert abs(data["remaining_budget"] - (budget - data["total_cost"])) < 0.01

    def test_recommendations_zero_budget(self, client):
        """Test that a zero budget recommends nothing."""
        data = client.get("/api/restocking/recommendations?budget=0").json()
        assert data["items"] == []
        assert data["total_cost"] == 0

    def test_recommendations_quantity_capped_by_shortfall(self, client):
        """Test that no item is recommended beyond what is actually needed."""
        data = client.get("/api/restocking/recommendations?budget=500000").json()
        for item in data["items"]:
            assert 0 < item["recommended_quantity"] <= item["shortfall"]
            assert item["shortfall"] == item["forecasted_demand"] - item["quantity_on_hand"]
            assert abs(item["total_cost"] - item["recommended_quantity"] * item["unit_cost"]) < 0.01

    def test_recommendations_skip_items_without_shortfall(self, client):
        """Test that items already covered by stock (MTR-304) are never recommended."""
        data = client.get("/api/restocking/recommendations?budget=500000").json()
        assert "MTR-304" not in [item["sku"] for item in data["items"]]

    def test_recommendations_fund_increasing_trend_first(self, client):
        """Test that increasing-trend items come before stable ones."""
        data = client.get("/api/restocking/recommendations?budget=500000").json()
        trends = [item["trend"] for item in data["items"]]
        last_increasing = max(i for i, t in enumerate(trends) if t == "increasing")
        first_other = min(i for i, t in enumerate(trends) if t != "increasing")
        assert last_increasing < first_other

    def test_recommendations_larger_budget_buys_at_least_as_much(self, client):
        """Test that raising the budget never lowers the amount spent."""
        small = client.get("/api/restocking/recommendations?budget=50000").json()
        large = client.get("/api/restocking/recommendations?budget=200000").json()
        assert large["total_cost"] >= small["total_cost"]

    def test_recommendations_requires_budget(self, client):
        """Test that a missing budget is a validation error."""
        assert client.get("/api/restocking/recommendations").status_code == 422

    def test_recommendations_negative_budget(self, client):
        """Test that a negative budget is rejected."""
        assert client.get("/api/restocking/recommendations?budget=-1").status_code == 422


class TestRestockingOrders:
    """Test suite for submitting and listing restocking orders."""

    def test_no_orders_initially(self, client):
        """Test that the order list starts empty."""
        response = client.get("/api/restocking/orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_order(self, client):
        """Test submitting an order returns 201 and server-computed totals."""
        response = client.post("/api/restocking/orders", json={
            "items": [{"sku": "WDG-001", "quantity": 10}, {"sku": "CTL-330", "quantity": 2}]
        })
        assert response.status_code == 201

        order = response.json()
        assert order["order_number"].startswith("RST-")
        assert order["status"] == "Submitted"
        assert len(order["items"]) == 2
        # WDG-001: 10 x 485.00, CTL-330: 2 x 920.00
        assert abs(order["total_cost"] - 6690.00) < 0.01

    def test_order_lead_time_is_slowest_item(self, client):
        """Test that lead time is the longest of the items (WDG-001 14d, CTL-330 18d)."""
        order = client.post("/api/restocking/orders", json={
            "items": [{"sku": "WDG-001", "quantity": 1}, {"sku": "CTL-330", "quantity": 1}]
        }).json()
        assert order["lead_time_days"] == 18

    def test_order_expected_delivery_matches_lead_time(self, client):
        """Test that expected delivery is the submitted date plus the lead time."""
        from datetime import datetime
        order = client.post("/api/restocking/orders", json={
            "items": [{"sku": "FLT-405", "quantity": 5}]
        }).json()
        submitted = datetime.fromisoformat(order["submitted_date"])
        expected = datetime.fromisoformat(order["expected_delivery"])
        assert (expected - submitted).days == order["lead_time_days"] == 7

    def test_order_ignores_client_supplied_prices(self, client):
        """Test that pricing comes from the server, not the request body."""
        order = client.post("/api/restocking/orders", json={
            "items": [{"sku": "FLT-405", "quantity": 1, "unit_cost": 0.01}]
        }).json()
        assert order["items"][0]["unit_cost"] == 88.0

    def test_zero_quantity_lines_are_dropped(self, client):
        """Test that zero-quantity lines are not included in the order."""
        order = client.post("/api/restocking/orders", json={
            "items": [{"sku": "FLT-405", "quantity": 5}, {"sku": "WDG-001", "quantity": 0}]
        }).json()
        assert [i["sku"] for i in order["items"]] == ["FLT-405"]

    def test_create_order_empty_items(self, client):
        """Test that an order with no purchasable items is rejected."""
        for items in ([], [{"sku": "FLT-405", "quantity": 0}]):
            response = client.post("/api/restocking/orders", json={"items": items})
            assert response.status_code == 400
            assert "detail" in response.json()

    def test_create_order_unknown_sku(self, client):
        """Test that an unknown SKU is rejected and nothing is stored."""
        response = client.post("/api/restocking/orders", json={"items": [{"sku": "NOPE-000", "quantity": 1}]})
        assert response.status_code == 400
        assert "unknown sku" in response.json()["detail"].lower()
        assert client.get("/api/restocking/orders").json() == []

    def test_create_order_invalid_body(self, client):
        """Test that a malformed body is a validation error."""
        assert client.post("/api/restocking/orders", json={}).status_code == 422

    def test_orders_listed_newest_first(self, client):
        """Test that submitted orders appear in the list, newest first."""
        first = client.post("/api/restocking/orders", json={"items": [{"sku": "FLT-405", "quantity": 1}]}).json()
        second = client.post("/api/restocking/orders", json={"items": [{"sku": "WDG-001", "quantity": 1}]}).json()
        assert first["order_number"] != second["order_number"]

        listed = client.get("/api/restocking/orders").json()
        assert [o["order_number"] for o in listed] == [second["order_number"], first["order_number"]]
