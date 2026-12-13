from django.contrib.staticfiles import finders
from django.test import SimpleTestCase


class SchemaTest(SimpleTestCase):
    def test_schema_only_lists_implemented_api_methods(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        paths = response.json()["paths"]
        operation_ids = set()
        for url, methods in paths.items():
            for method, operation in methods.items():
                with self.subTest(url=url, method=method):
                    self.assertNotIn(operation["operationId"], operation_ids)
                    operation_ids.add(operation["operationId"])
                    self.assertTrue(operation["summary"])
                    self.assertTrue(operation["tags"])
                    for code, details in operation["responses"].items():
                        if code != "204":
                            self.assertIn("content", details, f"HTTP {code}")
        self.assertEqual(
            {path: set(operations) for path, operations in paths.items()},
            {
                "/api/v1/health/": {"get"},
                "/api/v1/catalog/categories/": {"get"},
                "/api/v1/catalog/dishes/": {"get"},
                "/api/v1/catalog/dishes/{dish_id}/": {"get"},
                "/api/v1/reservations/": {"get", "post"},
                "/api/v1/reservations/tables/": {"get"},
                "/api/v1/reservations/{reservation_id}/confirm/": {"post"},
                "/api/v1/reservations/{reservation_id}/seat/": {"post"},
                "/api/v1/reservations/{reservation_id}/cancel/": {"post"},
                "/api/v1/analytics/summary/": {"get"},
                "/api/v1/analytics/dishes/": {"get"},
                "/api/v1/analytics/payment-methods/": {"get"},
                "/api/v1/analytics/shifts/": {"get"},
                "/api/v1/analytics/waiters/": {"get"},
                "/api/v1/analytics/compare/": {"get"},
                "/api/v1/analytics/export/{report}/": {"get"},
                "/api/v1/cart/": {"get", "post"},
                "/api/v1/cart/items/": {"post"},
                "/api/v1/cart/items/{item_id}/": {"patch", "delete"},
                "/api/v1/staff/login/": {"post"},
                "/api/v1/staff/token/refresh/": {"post"},
                "/api/v1/staff/me/": {"get"},
                "/api/v1/staff/password-reset/": {"post"},
                "/api/v1/staff/password-reset/confirm/": {"post"},
                "/api/v1/shifts/": {"post"},
                "/api/v1/shifts/current/": {"get"},
                "/api/v1/shifts/current/close/": {"post"},
                "/api/v1/shifts/{shift_id}/": {"get"},
                "/api/v1/shifts/current/employees/": {"get", "post"},
                "/api/v1/shifts/current/table-assignments/": {"get", "post"},
                "/api/v1/shifts/current/my-tables/": {"get"},
                "/api/v1/shifts/current/waiter-workload/": {"get"},
                "/api/v1/shifts/current/table-assignments/auto/": {"post"},
                "/api/v1/shifts/current/table-assignments/{table_id}/": {"patch"},
                "/api/v1/orders/": {"get", "post"},
                "/api/v1/orders/ready-items/": {"get"},
                "/api/v1/orders/{order_id}/": {"get", "patch"},
                "/api/v1/orders/{order_id}/payment/": {"get", "post"},
                "/api/v1/orders/{order_id}/payment-status/": {"get"},
                "/api/v1/orders/{order_id}/complete/": {"post"},
                "/api/v1/orders/{order_id}/items/": {"post"},
                "/api/v1/orders/{order_id}/items/{item_id}/": {"patch", "delete"},
                "/api/v1/orders/{order_id}/items/{item_id}/serve/": {"post"},
                "/api/v1/orders/{order_id}/send-to-kitchen/": {"post"},
                "/api/v1/orders/kitchen/queue/": {"get"},
                "/api/v1/orders/kitchen/queue/{item_id}/": {"get"},
                "/api/v1/orders/kitchen/queue/{item_id}/start/": {"post"},
                "/api/v1/orders/kitchen/queue/{item_id}/ready/": {"post"},
            },
        )

    def test_schema_describes_cart_operations_and_token(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        paths = response.json()["paths"]
        self.assertIn("get", paths["/api/v1/health/"])

        for path, method, statuses in (
            ("/api/v1/cart/", "get", ("200",)),
            ("/api/v1/cart/", "post", ("200", "201")),
            ("/api/v1/cart/items/", "post", ("200", "201")),
            ("/api/v1/cart/items/{item_id}/", "patch", ("200",)),
            ("/api/v1/cart/items/{item_id}/", "delete", ("204",)),
        ):
            with self.subTest(path=path, method=method):
                operation = paths[path][method]
                self.assertIn("400", operation["responses"])
                self.assertIn("404", operation["responses"])
                self.assertFalse(any(operation.get("security", [])))
                token = next(
                    parameter for parameter in operation["parameters"]
                    if parameter["name"] == "X-Cart-Token"
                )
                self.assertEqual(token["in"], "header")
                creates_cart = path == "/api/v1/cart/" and method == "post"
                self.assertEqual(token.get("required", False), not creates_cart)
                for status in statuses:
                    headers = operation["responses"][status]["headers"]
                    self.assertIn("X-Cart-Token", headers)

    def test_schema_describes_staff_tokens_and_protected_profile(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        paths = schema["paths"]
        components = schema["components"]
        schemas = components["schemas"]
        self.assertEqual(
            components["securitySchemes"]["jwtAuth"],
            {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"},
        )

        for path, request_fields, response_fields in (
            ("login", {"username", "password"}, {"access", "refresh"}),
            ("token/refresh", {"refresh"}, {"access"}),
        ):
            with self.subTest(path=path):
                operation = paths[f"/api/v1/staff/{path}/"]["post"]
                self.assertFalse(operation.get("security"))
                self.assertIn("401", operation["responses"])
                request_ref = operation["requestBody"]["content"][
                    "application/json"
                ]["schema"]["$ref"]
                response_ref = operation["responses"]["200"]["content"][
                    "application/json"
                ]["schema"]["$ref"]
                request_schema = schemas[request_ref.rsplit("/", 1)[-1]]
                response_schema = schemas[response_ref.rsplit("/", 1)[-1]]
                self.assertEqual(
                    set(request_schema["properties"]), request_fields
                )
                self.assertEqual(
                    set(response_schema["properties"]), response_fields
                )

        profile = paths["/api/v1/staff/me/"]["get"]
        self.assertEqual(profile["security"], [{"jwtAuth": []}])
        self.assertEqual(set(profile["responses"]), {"200", "401", "403"})
        profile_ref = profile["responses"]["200"]["content"][
            "application/json"
        ]["schema"]["$ref"]
        self.assertEqual(
            set(schemas[profile_ref.rsplit("/", 1)[-1]]["properties"]),
            {"id", "first_name", "last_name", "username", "role"},
        )

    def test_schema_describes_shift_requests_and_jwt(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        schema = response.json()
        schemas = schema["components"]["schemas"]
        for suffix, method, statuses in (
            ("", "post", {"201", "409"}),
            ("current/", "get", {"200", "404"}),
            ("current/employees/", "get", {"200", "404"}),
            ("current/employees/", "post", {"201", "400", "404", "409"}),
            ("current/table-assignments/", "get", {"200", "404"}),
            ("current/table-assignments/", "post", {"201", "400", "404", "409"}),
        ):
            with self.subTest(suffix=suffix, method=method):
                operation = schema["paths"][f"/api/v1/shifts/{suffix}"][method]
                self.assertEqual(operation["security"], [{"jwtAuth": []}])
                self.assertEqual(operation["tags"], ["Рабочие смены"])
                self.assertEqual(
                    set(operation["responses"]), statuses | {"401", "403"}
                )

        for suffix, fields in (
            ("employees", {"employee_id"}),
            ("table-assignments", {"table_id", "waiter_id"}),
        ):
            path = f"/api/v1/shifts/current/{suffix}/"
            operation = schema["paths"][path]["post"]
            request_ref = operation["requestBody"]["content"][
                "application/json"
            ]["schema"]["$ref"]
            request_schema = schemas[request_ref.rsplit("/", 1)[-1]]
            self.assertEqual(set(request_schema["properties"]), fields)
            self.assertEqual(set(request_schema["required"]), fields)

    def test_schema_describes_order_operations_and_jwt(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        paths = schema["paths"]
        schemas = schema["components"]["schemas"]
        for component, status_enum in (
            ("Shift", "StatusEnum"), ("Order", "OrderStatusEnum"),
        ):
            status_property = schemas[component]["properties"]["status"]
            self.assertEqual(
                status_property["allOf"][0]["$ref"],
                f"#/components/schemas/{status_enum}",
            )
        orders_path = "/api/v1/orders/"
        operations = paths[orders_path]
        self.assertEqual(
            {parameter["name"] for parameter in operations["get"]["parameters"]},
            {"status", "table_id", "employee_id", "search", "page"},
        )
        paginated = operations["get"]["responses"]["200"]["content"][
            "application/json"
        ]["schema"]["$ref"]
        self.assertEqual(
            set(schemas[paginated.rsplit("/", 1)[-1]]["properties"]),
            {"count", "next", "previous", "results"},
        )

        for suffix, method, fields, responses in (
            ("", "get", None, {"200", "400", "404"}),
            ("", "post", {"table_id", "comment"}, {"201", "400", "409"}),
            ("{order_id}/", "get", None, {"200", "404"}),
            ("{order_id}/", "patch", {"comment"}, {"200", "400", "404", "409"}),
            (
                "{order_id}/items/", "post", {"dish_id", "quantity", "comment"},
                {"201", "400", "404", "409"},
            ),
            (
                "{order_id}/items/{item_id}/", "patch", {"quantity"},
                {"200", "400", "404", "409"},
            ),
            (
                "{order_id}/items/{item_id}/", "delete", None,
                {"204", "404", "409"},
            ),
        ):
            with self.subTest(path=suffix, method=method):
                operation = paths[f"{orders_path}{suffix}"][method]
                self.assertEqual(operation["tags"], ["Заказы"])
                self.assertEqual(operation["security"], [{"jwtAuth": []}])
                self.assertEqual(
                    set(operation["responses"]), responses | {"401", "403"}
                )
                if fields is not None:
                    ref = operation["requestBody"]["content"][
                        "application/json"
                    ]["schema"]["$ref"]
                    self.assertEqual(
                        set(schemas[ref.rsplit("/", 1)[-1]]["properties"]),
                        fields,
                    )

    def test_schema_describes_kitchen_queue_and_transitions(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        paths = schema["paths"]
        orders = "/api/v1/orders/"
        queue = "kitchen/queue/"
        for suffix, method, errors in (
            ("{order_id}/send-to-kitchen/", "post", {"404", "409"}),
            (queue, "get", {"400"}),
            (f"{queue}{{item_id}}/", "get", {"404"}),
            (f"{queue}{{item_id}}/start/", "post", {"404", "409"}),
            (f"{queue}{{item_id}}/ready/", "post", {"404", "409"}),
        ):
            with self.subTest(path=suffix, method=method):
                operation = paths[f"{orders}{suffix}"][method]
                self.assertEqual(operation["security"], [{"jwtAuth": []}])
                self.assertEqual(
                    set(operation["responses"]), {"200", "401", "403"} | errors
                )
                if method == "post":
                    self.assertNotIn("requestBody", operation)

        list_operation = paths[f"{orders}{queue}"]["get"]
        self.assertEqual(list_operation["tags"], ["Кухня"])
        self.assertEqual(
            {param["name"] for param in list_operation["parameters"]},
            {"station", "status"},
        )
        payload = list_operation["responses"]["200"]["content"][
            "application/json"
        ]["schema"]
        self.assertEqual(payload["type"], "array")
        self.assertEqual(payload["items"]["$ref"], "#/components/schemas/KitchenItem")
        fields = schema["components"]["schemas"]["KitchenItem"]["properties"]
        self.assertEqual(
            set(fields),
            {
                "id", "order_number", "table_number", "dish_name", "quantity",
                "comment", "station", "preparation_status", "queued_at",
                "cooking_started_at", "cooking_finished_at",
            },
        )

    def test_schema_describes_payment_completion_and_close_shift(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        schema = response.json()
        components = schema["components"]["schemas"]
        cases = (
            (
                "orders/{order_id}/payment/", "post",
                {"201", "400", "404", "409"}, "method",
            ),
            ("orders/{order_id}/payment/", "get", {"200", "404"}, None),
            ("orders/{order_id}/payment-status/", "get", {"200", "404"}, None),
            ("orders/{order_id}/complete/", "post", {"200", "404", "409"}, None),
            (
                "shifts/current/close/", "post", {"200", "400", "404", "409"},
                "shift_id",
            ),
            ("shifts/{shift_id}/", "get", {"200", "404"}, None),
        )
        for suffix, method, responses, request_field in cases:
            with self.subTest(suffix=suffix, method=method):
                operation = schema["paths"][f"/api/v1/{suffix}"][method]
                self.assertEqual(operation["security"], [{"jwtAuth": []}])
                self.assertEqual(
                    set(operation["responses"]), responses | {"401", "403"}
                )
                if request_field is None:
                    self.assertNotIn("requestBody", operation)
                else:
                    payload = operation["requestBody"]["content"]["application/json"]
                    ref = payload["schema"]["$ref"]
                    request_schema = components[ref.rsplit("/", 1)[-1]]
                    self.assertEqual(set(request_schema["properties"]), {request_field})
                    self.assertEqual(request_schema["required"], [request_field])

    def test_swagger_uses_server_schema_and_local_assets(self):
        response = self.client.get("/api/swagger/")
        self.assertContains(response, "/api/schema/")
        for asset in ("swagger-ui.css", "swagger-ui-bundle.js"):
            with self.subTest(asset=asset):
                path = f"drf_spectacular_sidecar/swagger-ui-dist/{asset}"
                self.assertContains(response, f"/static/{path}")
                self.assertIsNotNone(finders.find(path))

    def test_schema_describes_analytics_filters_jwt_and_csv(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        paths = response.json()["paths"]
        filters = {"period", "date_from", "date_to", "shift_id"}
        reports = (
            "summary", "dishes", "payment-methods", "shifts", "waiters", "compare",
        )
        for report in reports:
            with self.subTest(report=report):
                operation = paths[f"/api/v1/analytics/{report}/"]["get"]
                self.assertEqual(operation["security"], [{"jwtAuth": []}])
                self.assertEqual(operation["tags"], ["Аналитика"])
                self.assertEqual(
                    set(operation["responses"]), {"200", "400", "401", "403", "404"}
                )
                expected = filters
                if report == "dishes":
                    expected = filters | {"limit", "sort"}
                self.assertEqual(
                    {param["name"] for param in operation["parameters"]}, expected
                )
                self.assertIn(
                    "application/json", operation["responses"]["200"]["content"]
                )

        export = paths["/api/v1/analytics/export/{report}/"]["get"]
        self.assertEqual(export["security"], [{"jwtAuth": []}])
        path_param = next(
            param for param in export["parameters"] if param["in"] == "path"
        )
        self.assertEqual(
            set(path_param["schema"]["enum"]),
            {"summary", "dishes", "payment-methods", "shifts", "waiters"},
        )
        csv_response = export["responses"]["200"]
        self.assertIn("Content-Disposition", csv_response["headers"])
        self.assertEqual(
            csv_response["content"]["text/csv"]["schema"],
            {"type": "string", "format": "binary"},
        )
        for status in ("400", "401", "403", "404"):
            content = export["responses"][status]["content"]
            self.assertEqual(set(content), {"application/json"})

    def test_schema_describes_table_service_permissions_and_payloads(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        schema = response.json()
        schemas = schema["components"]["schemas"]
        cases = (
            ("shifts/current/my-tables/", "get", {"200", "404"}, None, set()),
            ("shifts/current/waiter-workload/", "get", {"200", "404"}, None, set()),
            (
                "shifts/current/table-assignments/auto/", "post",
                {"201", "400", "404", "409"}, "table_id", set(),
            ),
            (
                "shifts/current/table-assignments/{table_id}/", "patch",
                {"200", "400", "404", "409"}, "waiter_id", {"table_id"},
            ),
            ("orders/ready-items/", "get", {"200"}, None, set()),
            (
                "orders/{order_id}/items/{item_id}/serve/", "post",
                {"200", "404", "409"}, None, {"order_id", "item_id"},
            ),
        )
        for suffix, method, codes, body_field, path_fields in cases:
            with self.subTest(suffix=suffix):
                operation = schema["paths"][f"/api/v1/{suffix}"][method]
                self.assertEqual(operation["security"], [{"jwtAuth": []}])
                self.assertEqual(operation["tags"], ["Обслуживание столов"])
                self.assertEqual(set(operation["responses"]), codes | {"401", "403"})
                parameters = operation.get("parameters", ())
                self.assertEqual(
                    {param["name"] for param in parameters if param["in"] == "path"},
                    path_fields,
                )
                if body_field is None:
                    self.assertNotIn("requestBody", operation)
                else:
                    ref = operation["requestBody"]["content"][
                        "application/json"
                    ]["schema"]["$ref"]
                    self.assertEqual(
                        set(schemas[ref.rsplit("/", 1)[-1]]["properties"]),
                        {body_field},
                    )

        service_table = schemas["ServiceTable"]["properties"]
        self.assertTrue({
            "table_id", "table_number", "capacity", "status",
            "active_orders", "ready_item_count",
        }.issubset(service_table))
        self.assertIn("served_at", schemas["ServedItem"]["properties"])

    def test_schema_documents_public_password_reset_operations(self):
        response = self.client.get(
            "/api/schema/", HTTP_ACCEPT="application/vnd.oai.openapi+json"
        )
        self.assertEqual(response.status_code, 200)
        schema = response.json()
        schemas = schema["components"]["schemas"]
        for path, fields in (
            ("password-reset", {"email"}),
            ("password-reset/confirm", {
                "uid", "token", "new_password", "new_password_confirm",
            }),
        ):
            with self.subTest(path=path):
                operation = schema["paths"][f"/api/v1/staff/{path}/"]["post"]
                self.assertFalse(any(operation.get("security", [])))
                self.assertEqual(set(operation["responses"]), {"200", "400", "429"})
                request_ref = operation["requestBody"]["content"][
                    "application/json"
                ]["schema"]["$ref"]
                response_ref = operation["responses"]["200"]["content"][
                    "application/json"
                ]["schema"]["$ref"]
                request_schema = schemas[request_ref.rsplit("/", 1)[-1]]
                response_schema = schemas[response_ref.rsplit("/", 1)[-1]]
                self.assertEqual(set(request_schema["properties"]), fields)
                self.assertEqual(set(request_schema["required"]), fields)
                self.assertEqual(set(response_schema["properties"]), {"detail"})
