"""Train-Ticket 业务工作负载（Locust，固定场景统一实验条件）。

覆盖关键业务路径：登录 -> 查票（余票/车站/车次）-> 联系人 -> 下单预订。
经 ts-gateway-service（/api/v1/*）路由到后端微服务，驱动全链路 trace。

默认种子用户：fdse_microservice / 111111（tsdb-mysql 初始化数据）。
查票/车站/车次浏览始终可用；下单为 best-effort（依赖车次/联系人数据，
无数据时优雅跳过，不产生误报失败）。
"""
import random

from locust import HttpUser, task, between

USERNAME = "fdse_microservice"
PASSWORD = "111111"

STATIONS = ["shanghai", "beijing", "nanjing", "suzhou", "hangzhou",
            "jinan", "shijiazhuang", "taiyuan", "wuxi", "xuzhou", "zhenjiang"]
# 站点对齐 ts 库种子路线（route/route_stations 实际存在的方向）：
# nanjing->shanghai、shanghai->suzhou、suzhou->shanghai 可命中车次；
# shanghai->beijing 等无种子路线，查询恒空会导致下单/支付链路零流量。
TRIP_PAIRS = [("nanjing", "shanghai"), ("shanghai", "suzhou"),
              ("suzhou", "shanghai")]
# 普速车次（trip2 表）对应路线：走 travel2 -> preserveOther -> order-other/inside-payment 链
OTHER_PAIRS = [("nanjing", "beijing"), ("shanghai", "taiyuan"),
               ("taiyuan", "shanghai")]
DEPARTURE_DATES = ["2026-12-25", "2026-12-26", "2026-12-27", "2026-12-28"]


class TrainTicketUser(HttpUser):
    wait_time = between(1, 4)
    token = None
    user_id = None

    def on_start(self):
        self._login()

    def _login(self):
        with self.client.post("/api/v1/users/login",
                              json={"username": USERNAME, "password": PASSWORD},
                              name="/api/v1/users/login", catch_response=True) as resp:
            try:
                data = resp.json().get("data") or {}
                if resp.status_code == 200 and data.get("token"):
                    self.token = data["token"]
                    self.user_id = data.get("userId")
                    resp.success()
                else:
                    resp.failure(f"login failed: {resp.text[:120]}")
            except Exception as e:
                resp.failure(f"login parse error: {e}")

    def _auth(self):
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(10)
    def query_trips(self):
        """查余票：travel -> basic/station/route/train 全链路。"""
        start, end = random.choice(TRIP_PAIRS)
        self.client.post("/api/v1/travelservice/trips/left",
                         json={"startPlace": start, "endPlace": end,
                               "departureTime": random.choice(DEPARTURE_DATES)},
                         headers=self._auth(), name="/api/v1/travelservice/trips/left")

    @task(4)
    def browse_stations_trains(self):
        self.client.get("/api/v1/stationservice/stations",
                        headers=self._auth(), name="/api/v1/stationservice/stations")
        self.client.get("/api/v1/trainservice/trains",
                        headers=self._auth(), name="/api/v1/trainservice/trains")

    @task(3)
    def query_contacts(self):
        self.client.get("/api/v1/contactservice/contacts",
                        headers=self._auth(), name="/api/v1/contactservice/contacts")

    @task(2)
    def query_routes(self):
        start, end = random.choice(TRIP_PAIRS)
        self.client.post("/api/v1/routeplanservice/routePlan/cheapestRoute",
                         json={"startStation": start, "endStation": end,
                               "travelDate": random.choice(DEPARTURE_DATES), "num": 5},
                         headers=self._auth(), name="/api/v1/routeplanservice/routePlan")

    @task(2)
    def preserve_order(self):
        """best-effort 下单：查票 -> 取联系人 -> 预订。无数据时优雅跳过。"""
        if not self.token:
            self._login()
            if not self.token:
                return
        start, end = random.choice(TRIP_PAIRS)
        date = random.choice(DEPARTURE_DATES)
        with self.client.post("/api/v1/travelservice/trips/left",
                              json={"startPlace": start, "endPlace": end,
                                    "departureTime": date},
                              headers=self._auth(),
                              name="/api/v1/travelservice/trips/left [order]",
                              catch_response=True) as resp:
            try:
                trips = resp.json().get("data") or []
                resp.success()
            except Exception:
                trips = []
                resp.success()
        if not trips:
            return  # 无车次数据，跳过下单（非故障）
        trip = random.choice(trips)
        trip_id = trip.get("tripId") or trip.get("id")
        # trips/left 返回的 tripId 是 {type, number} 对象，preserve 需要 "G1236" 字符串
        if isinstance(trip_id, dict):
            trip_id = f"{trip_id.get('type', '')}{trip_id.get('number', '')}"
        if not trip_id:
            return
        contacts = []
        with self.client.get("/api/v1/contactservice/contacts",
                             headers=self._auth(),
                             name="/api/v1/contactservice/contacts [order]",
                             catch_response=True) as resp:
            try:
                contacts = resp.json().get("data") or []
                resp.success()
            except Exception:
                resp.success()
        contacts_id = contacts[0].get("id") if contacts else None
        if not contacts_id:
            return
        # trips/left 返回的车次均在 trip 表，统一走 preserve（order 链）
        with self.client.post("/api/v1/preserveservice/preserve",
                              json={"accountId": self.user_id, "contactsId": contacts_id,
                                    "tripId": trip_id, "seatType": 2, "date": date,
                                    "from": start, "to": end, "assurance": 0,
                                    "loginToken": self.token},
                              headers=self._auth(),
                              name="/api/v1/preserveservice/preserve",
                              catch_response=True) as resp:
            # 400 = 车次/座位数据缺失（种子数据不全），best-effort 跳过不算失败
            if resp.status_code == 400:
                resp.success()
            elif resp.status_code >= 500:
                resp.failure(f"preserve server error: {resp.status_code}")

    @task(2)
    def preserve_other_order(self):
        """普速下单：查路线 -> travel2 按路线取车次 -> preserveOther，驱动 inside-payment 链。"""
        if not self.token or not self.user_id:
            return
        start, end = random.choice(OTHER_PAIRS)
        date = random.choice(DEPARTURE_DATES)
        with self.client.get(f"/api/v1/routeservice/routes/{start}/{end}",
                             headers=self._auth(),
                             name="/api/v1/routeservice/routes [other]",
                             catch_response=True) as resp:
            try:
                routes = resp.json().get("data") or []
                resp.success()
            except Exception:
                routes = []
                resp.success()
        if not routes:
            return
        route_ids = [r["id"] for r in routes if r.get("id")]
        with self.client.post("/api/v1/travel2service/trips/routes",
                              json=route_ids, headers=self._auth(),
                              name="/api/v1/travel2service/trips/routes",
                              catch_response=True) as resp:
            try:
                groups = resp.json().get("data") or []
                resp.success()
            except Exception:
                groups = []
                resp.success()
        trips = [t for g in groups for t in (g or [])]
        if not trips:
            return
        trip = random.choice(trips)
        tid = trip.get("tripId") or {}
        trip_id = f"{tid.get('type', '')}{tid.get('number', '')}" if isinstance(tid, dict) else str(tid)
        if not trip_id:
            return
        with self.client.get("/api/v1/contactservice/contacts",
                             headers=self._auth(),
                             name="/api/v1/contactservice/contacts [other]",
                             catch_response=True) as resp:
            try:
                contacts = resp.json().get("data") or []
                resp.success()
            except Exception:
                contacts = []
                resp.success()
        if not contacts:
            return
        with self.client.post("/api/v1/preserveotherservice/preserveOther",
                              json={"accountId": self.user_id,
                                    "contactsId": contacts[0]["id"],
                                    "tripId": trip_id, "seatType": 2, "date": date,
                                    "from": start, "to": end, "assurance": 0,
                                    "loginToken": self.token},
                              headers=self._auth(),
                              name="/api/v1/preserveotherservice/preserveOther",
                              catch_response=True) as resp:
            if resp.status_code == 400:
                resp.success()
            elif resp.status_code >= 500:
                resp.failure(f"preserveOther server error: {resp.status_code}")

    @task(3)
    def pay_order(self):
        """best-effort 支付：查未支付订单 -> 支付，驱动 payment/inside-payment 链。"""
        if not self.token or not self.user_id:
            return
        for refresh_path, pay_path, name in (
            ("/api/v1/orderservice/order/refresh",
             "/api/v1/paymentservice/payment", "payment"),
            ("/api/v1/orderOtherService/orderOther/refresh",
             "/api/v1/inside_pay_service/inside_payment", "inside_payment"),
        ):
            with self.client.post(refresh_path,
                                  json={"loginId": self.user_id,
                                        "enableStateQuery": False},
                                  headers=self._auth(),
                                  name=f"{refresh_path} [pay]",
                                  catch_response=True) as resp:
                try:
                    orders = resp.json().get("data") or []
                    resp.success()
                except Exception:
                    orders = []
                    resp.success()
            unpaid = [o for o in orders if o.get("status") == 0]
            if not unpaid:
                continue
            order = random.choice(unpaid)
            with self.client.post(pay_path,
                                  json={"orderId": order.get("id"),
                                        "userId": self.user_id,
                                        "price": str(order.get("price") or "0"),
                                        # inside_payment 用 tripId 首字母区分 order/order-other，必传
                                        "tripId": order.get("trainNumber") or ""},
                                  headers=self._auth(),
                                  name=f"/api/v1/{name} [pay]",
                                  catch_response=True) as resp:
                # 订单状态竞态/余额不足等业务拒绝不算故障
                if resp.status_code < 500:
                    resp.success()
                else:
                    resp.failure(f"{name} server error: {resp.status_code}")