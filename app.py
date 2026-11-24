from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import os
import re
from urllib.parse import unquote

import requests
from flask import Flask, jsonify, request


app = Flask(__name__)
app.json.ensure_ascii = False


BASE_URL = "https://aion2.plaync.com"

API_KEY = os.environ.get(
    "AION2_API_KEY",
    ""
).strip()

MAX_BATCH = 150
MAX_WORKERS = 4
TIMEOUT = 15


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/154.0.0.0 Safari/537.36"
)


# ============================================================
# 이름 정리
# ============================================================

def clean_name(value):

    value = re.sub(
        r"<[^>]+>",
        "",
        str(value or "")
    )

    return html.unescape(
        value
    ).strip()


# ============================================================
# 서버 ID -> 종족
# ============================================================

def infer_race(server_id):

    server_id = int(
        server_id
    )

    if 1000 <= server_id < 2000:
        return 1

    if 2000 <= server_id < 3000:
        return 2

    raise ValueError(
        f"서버 ID로 종족을 판별할 수 없습니다: {server_id}"
    )


# ============================================================
# NC 요청 헤더
# ============================================================

def make_headers(referer=None):

    headers = {

        "User-Agent":
            USER_AGENT,

        "Accept":
            "application/json, text/plain, */*",

        "Accept-Language":
            "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
    }

    if referer:

        headers["Referer"] = (
            referer
        )

    return headers


# ============================================================
# 아이템레벨 추출
# ============================================================

def find_item_level(info):

    stat_list = (
        (info.get("stat") or {})
        .get("statList")
        or []
    )

    for item in stat_list:

        if not isinstance(
            item,
            dict
        ):
            continue

        if (
            item.get("type") == "ItemLevel"
            or
            item.get("name") == "아이템레벨"
        ):
            return item.get(
                "value"
            )

    return None


# ============================================================
# API KEY 확인
#
# Cloudtype 환경변수 AION2_API_KEY가 비어 있으면
# 인증 없이 사용
# ============================================================

def authorized():

    if not API_KEY:
        return True

    return (
        request.headers.get(
            "X-API-Key",
            ""
        )
        == API_KEY
    )


# ============================================================
# 캐릭터 조회
# ============================================================

def lookup_character(
    name,
    server_id
):

    name = str(
        name or ""
    ).strip()

    server_id = int(
        server_id
    )

    if not name:

        return {

            "success": False,

            "name":
                name,

            "serverId":
                server_id,

            "error":
                "캐릭터명이 비어 있습니다."
        }


    try:

        race = infer_race(
            server_id
        )

        session = (
            requests.Session()
        )


        # ====================================================
        # 1. 캐릭터 검색
        # ====================================================

        search_response = session.get(

            BASE_URL
            + "/ko-kr/api/search/aion2/search/v2/character",

            params={
                "keyword":
                    name,

                "race":
                    race,

                "serverId":
                    server_id,

                "page":
                    1,

                "size":
                    40
            },

            headers=
                make_headers(
                    BASE_URL
                    + "/ko-kr/"
                ),

            timeout=
                TIMEOUT
        )


        search_response.raise_for_status()


        search_json = (
            search_response.json()
        )


        exact = None


        for item in search_json.get(
            "list",
            []
        ):

            found_name = clean_name(
                item.get("name")
            )


            if found_name == name:

                exact = item
                break


        if (
            not exact
            or
            not exact.get(
                "characterId"
            )
        ):

            return {

                "success":
                    False,

                "name":
                    name,

                "serverId":
                    server_id,

                "error":
                    "정확히 일치하는 캐릭터를 찾지 못했습니다."
            }


        character_id = unquote(
            str(
                exact.get(
                    "characterId"
                )
            )
        )


        # ====================================================
        # 2. 상세정보
        # ====================================================

        info_response = session.get(

            BASE_URL
            + "/api/character/info",

            params={

                "lang":
                    "ko",

                "characterId":
                    character_id,

                "serverId":
                    server_id
            },

            headers=
                make_headers(
                    BASE_URL
                    + "/ko-kr/"
                ),

            timeout=
                TIMEOUT
        )


        info_response.raise_for_status()


        info = (
            info_response.json()
        )


        if (
            not isinstance(
                info,
                dict
            )
            or
            not info
        ):

            return {

                "success":
                    False,

                "name":
                    name,

                "serverId":
                    server_id,

                "error":
                    "AION2 상세 API가 빈 응답을 반환했습니다."
            }


        profile = (
            info.get(
                "profile"
            )
            or {}
        )


        return {

            "success":
                True,

            "name":
                profile.get(
                    "characterName"
                )
                or name,

            "className":
                profile.get(
                    "className"
                )
                or "",

            "combatPower":
                profile.get(
                    "combatPower"
                ),

            "itemLevel":
                find_item_level(
                    info
                ),

            "level":
                profile.get(
                    "characterLevel"
                ),

            "pcId":
                profile.get(
                    "pcId"
                ),

            "raceName":
                profile.get(
                    "raceName"
                )
                or "",

            "serverId":
                profile.get(
                    "serverId"
                )
                or server_id,

            "serverName":
                profile.get(
                    "serverName"
                )
                or exact.get(
                    "serverName"
                )
                or "",

            "regionName":
                profile.get(
                    "regionName"
                )
                or "",

            "profileImage":
                profile.get(
                    "profileImage"
                )
                or ""
        }


    except Exception as exc:

        return {

            "success":
                False,

            "name":
                name,

            "serverId":
                server_id,

            "error":
                str(exc)
        }


# ============================================================
# 인증
# ============================================================

@app.before_request
def check_api_key():

    if request.path == "/":

        return None


    if not authorized():

        return jsonify({

            "success":
                False,

            "error":
                "Unauthorized"

        }), 401


    return None


# ============================================================
# 서버 상태
# ============================================================

@app.get("/")
def home():

    return jsonify({

        "status":
            "ok",

        "service":
            "AION2 Legion API"
    })


# ============================================================
# 캐릭터 1명 조회
#
# /character?name=갹&serverId=2012
# ============================================================

@app.get("/character")
def character():

    name = request.args.get(
        "name",
        ""
    ).strip()


    server_id = request.args.get(
        "serverId",
        ""
    ).strip()


    if (
        not name
        or
        not server_id
    ):

        return jsonify({

            "success":
                False,

            "error":
                "name과 serverId가 필요합니다."

        }), 400


    try:

        result = lookup_character(

            name,

            int(
                server_id
            )
        )


    except ValueError:

        return jsonify({

            "success":
                False,

            "error":
                "serverId가 올바르지 않습니다."

        }), 400


    return jsonify(
        result
    ), (
        200
        if result.get(
            "success"
        )
        else 404
    )


# ============================================================
# 여러 캐릭터 일괄 조회
#
# POST /batch
#
# {
#   "characters": [
#     {"name":"갹","serverId":2012}
#   ]
# }
# ============================================================

@app.post("/batch")
def batch():

    body = (
        request.get_json(
            silent=True
        )
        or {}
    )


    characters = (
        body.get(
            "characters"
        )
        or []
    )


    if not isinstance(
        characters,
        list
    ):

        return jsonify({

            "success":
                False,

            "error":
                "characters는 배열이어야 합니다."

        }), 400


    if (
        len(
            characters
        )
        > MAX_BATCH
    ):

        return jsonify({

            "success":
                False,

            "error":
                f"한 번에 최대 {MAX_BATCH}명까지 조회할 수 있습니다."

        }), 400


    jobs = []


    for index, item in enumerate(
        characters
    ):

        if not isinstance(
            item,
            dict
        ):
            continue


        name = str(
            item.get(
                "name"
            )
            or ""
        ).strip()


        server_id = item.get(
            "serverId"
        )


        if (
            not name
            or
            server_id is None
        ):
            continue


        try:

            jobs.append((

                index,

                name,

                int(
                    server_id
                )
            ))


        except (
            TypeError,
            ValueError
        ):

            continue


    results_by_index = {}


    with ThreadPoolExecutor(
        max_workers=
            MAX_WORKERS
    ) as executor:


        future_map = {

            executor.submit(

                lookup_character,

                name,

                server_id

            ): index

            for (
                index,
                name,
                server_id
            )
            in jobs
        }


        for future in as_completed(
            future_map
        ):

            index = (
                future_map[
                    future
                ]
            )


            try:

                results_by_index[
                    index
                ] = (
                    future.result()
                )


            except Exception as exc:

                results_by_index[
                    index
                ] = {

                    "success":
                        False,

                    "error":
                        str(exc)
                }


    results = [

        results_by_index[
            index
        ]

        for (
            index,
            _,
            _
        )
        in jobs

        if index
        in results_by_index
    ]


    return jsonify({

        "success":
            True,

        "count":
            len(
                results
            ),

        "results":
            results
    })


# ============================================================
# 아르카나 조회 (기존 /character, /batch 독립)
# /arcana?name=갹&serverId=2012
# ============================================================

def _arcana_slot(item):
    """공식 장비 응답에서 아르카나 슬롯만 판별한다."""
    pos_name = str(item.get("slotPosName") or item.get("slotName") or "")
    if "arcana" in pos_name.lower() or "아르카나" in pos_name:
        return True
    pos = item.get("slotPos")
    try:
        # 공개 커뮤니티 구현의 아르카나 슬롯 범위 (41 이상).
        # 다른 고번호 슬롯을 잘못 포함하지 않도록 이름 확인 우선.
        return 41 <= int(pos) <= 46 and not pos_name
    except (TypeError, ValueError):
        return False


def _arcana_options(item, character_id, server_id):
    # One independent detail request for the equipped item, not catalog defaults.
    result = {"optionsStatus": "unavailable", "mainStats": [], "subStats": [], "subSkills": []}
    if item.get("id") is None or item.get("slotPos") is None:
        return result
    try:
        with requests.Session() as session:
            response = session.get(
                BASE_URL + "/api/character/equipment/item",
                params={"lang": "ko", "characterId": character_id, "serverId": server_id,
                        "id": item["id"], "slotPos": item["slotPos"],
                        "enchantLevel": item.get("enchantLevel") or 0,
                        "exceedLevel": item.get("exceedLevel") or 0},
                headers=make_headers(BASE_URL + "/ko-kr/characters/" + str(server_id) + "/" + character_id),
                timeout=TIMEOUT)
            response.raise_for_status()
            detail = response.json()
        if not isinstance(detail, dict):
            return result
        if isinstance(detail.get("itemDetail"), dict):
            detail = detail["itemDetail"]
        if not any(isinstance(detail.get(key), list) for key in ("mainStats", "subStats", "subSkills")):
            return result
        for key in ("mainStats", "subStats", "subSkills"):
            value_key = "level" if key == "subSkills" else "value"
            for row in detail.get(key) or []:
                if isinstance(row, dict) and row.get("name") and row.get(value_key) is not None:
                    result[key].append({"name": clean_name(row["name"]), value_key: row[value_key]})
        result["optionsStatus"] = "ok"
    except (requests.RequestException, ValueError, TypeError):
        pass
    return result


def lookup_arcana(name, server_id, include_options=False):
    name = str(name or "").strip()
    try:
        server_id = int(server_id)
        race = infer_race(server_id)
    except (TypeError, ValueError) as exc:
        return {"success": False, "name": name, "error": str(exc)}, 400

    if not name:
        return {"success": False, "error": "캐릭터명이 비어 있습니다."}, 400

    session = requests.Session()
    try:
        search_response = session.get(
            BASE_URL + "/ko-kr/api/search/aion2/search/v2/character",
            params={"keyword": name, "race": race, "serverId": server_id,
                    "page": 1, "size": 40},
            headers=make_headers(BASE_URL + "/ko-kr/"), timeout=TIMEOUT
        )
        search_response.raise_for_status()
        search_data = search_response.json()
        if not isinstance(search_data, dict):
            raise ValueError("캐릭터 검색 응답 형식이 올바르지 않습니다.")
        found = next((row for row in (search_data.get("list") or [])
                      if isinstance(row, dict) and clean_name(row.get("name")) == name
                      and row.get("characterId")), None)
        if not found:
            return {"success": False, "name": name, "serverId": server_id,
                    "error": "해당 서버에서 캐릭터를 찾지 못했습니다."}, 404
        character_id = unquote(str(found["characterId"]))
        equipment_response = session.get(
            BASE_URL + "/api/character/equipment",
            params={"lang": "ko", "characterId": character_id,
                    "serverId": server_id},
            headers=make_headers(BASE_URL + "/ko-kr/characters/" + str(server_id) + "/" + character_id),
            timeout=TIMEOUT
        )
        equipment_response.raise_for_status()
        data = equipment_response.json()
        if not isinstance(data, dict) or not data:
            return {"success": False, "name": name, "serverId": server_id,
                    "error": "장비 API가 빈 응답을 반환했습니다."}, 502
        equipment = data.get("equipment")
        if not isinstance(equipment, dict) or not isinstance(equipment.get("equipmentList"), list):
            return {"success": False, "name": name, "serverId": server_id,
                    "error": "장비 목록을 확인할 수 없습니다. (접근 제한 또는 응답 변경)"}, 502
        items = []
        selected = []
        for item in equipment["equipmentList"]:
            if not isinstance(item, dict) or not _arcana_slot(item):
                continue
            selected.append(item)
            items.append({
                "slot": str(item.get("slotPosName") or item.get("slotName") or item.get("slotPos") or ""),
                "name": clean_name(item.get("name")),
                "grade": item.get("grade") or item.get("gradeName") or "",
                "enchantLevel": item.get("enchantLevel") if item.get("enchantLevel") is not None else 0,
            })
        if include_options:
            with ThreadPoolExecutor(max_workers=3) as executor:
                details = executor.map(lambda item: _arcana_options(item, character_id, server_id), selected)
                for item, detail in zip(items, details):
                    item.update(detail)
        return {"success": True, "name": clean_name(found.get("name")) or name,
                "serverId": server_id, "arcana": items, "count": len(items)}, 200
    except (requests.RequestException, ValueError, TypeError) as exc:
        # 원본 API와 별도로 오류를 반환한다. 빈 장비 데이터를 성공 처리하지 않는다.
        return {"success": False, "name": name, "serverId": server_id,
                "error": "아르카나 조회 실패: " + str(exc)}, 502
    finally:
        session.close()


@app.get("/arcana")
def arcana():
    name = request.args.get("name", "").strip()
    server_id = request.args.get("serverId", "").strip()
    if not name or not server_id:
        return jsonify({"success": False, "error": "name과 serverId가 필요합니다."}), 400
    result, status = lookup_arcana(name, server_id, request.args.get("options") == "1")
    response = jsonify(result)
    # This endpoint is already public when no API key is configured. Allow read-only browser GET only in that case.
    if not API_KEY:
        response.headers["Access-Control-Allow-Origin"] = "*"
    return response, status


# ============================================================
# 직접 실행
# ============================================================

if __name__ == "__main__":

    app.run(

        host=
            "0.0.0.0",

        port=
            5000
    )
