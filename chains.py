"""극장사(CGV / 메가박스)에 따라 달라지는 부분을 여기서만 다룬다.

지점 값의 접두어로 어느 극장사인지 가른다.

    "0345"    -> CGV 대구         (지금까지 쓰던 형식 그대로)
    "MB1351"  -> 메가박스 코엑스

CGV 지점에 접두어를 붙이지 않는 것이 중요하다. state.json 의 회차 키가
지점 값으로 시작하는데(`지점|영화|날짜|시간|상영관`), 형식을 바꾸면 쌓아둔
기록이 전부 무효가 되어 이미 알린 회차를 다시 알리게 된다. prune_seen 도
'세 번째 조각이 날짜'라는 위치에 기대고 있어서 칸을 늘리면 같이 깨진다.
그래서 칸을 늘리는 대신 메가박스 쪽에만 접두어를 붙였다.
"""

from __future__ import annotations

import urllib.parse

import json

import cgv_api
import megabox_api

MEGABOX_PREFIX = "MB"

# 어느 극장사든 '조회가 막혔다'(403)는 이 둘 중 하나로 올라온다.
BLOCKED_ERRORS = (cgv_api.CloudflareBlocked, megabox_api.Blocked)

# 한 지점 조회가 실패하는 모든 경우. 차단뿐 아니라 서버가 JSON 대신
# HTML 오류 페이지를 주거나, 연결이 끊기거나, 응답이 깨진 것도 포함한다.
#
# 이게 없어서 사고가 났다. 2026-12-03, 메가박스가 예매 오픈 부하로
# HTML 오류 페이지를 돌려줬는데 MegaboxError 는 Blocked 가 아니라서
# 지점별 격리를 빠져나가 사이클 전체를 죽였다. 2시간 15분 동안 감시가
# 멈췄고 그 사이에 어벤져스 예매가 열렸다.
#
# 부모 클래스로 잡는다. 자식(Blocked)만 잡으면 또 같은 일이 난다.
SITE_ERRORS = (
    cgv_api.CgvError,
    megabox_api.MegaboxError,
    OSError,                 # 연결 끊김·타임아웃(URLError, TimeoutError 포함)
    json.JSONDecodeError,
)


def is_megabox(site):
    return str(site).upper().startswith(MEGABOX_PREFIX)


def code(site):
    """극장사 접두어를 뗀 실제 지점번호."""
    return str(site)[len(MEGABOX_PREFIX):] if is_megabox(site) else str(site)


def label(site):
    """알림 메시지에 붙는 극장사 이름."""
    return "메가박스" if is_megabox(site) else "CGV"


def gate(site, dates_only=False):
    """지점당 최소 요청으로 '변화 있었나'를 볼 값.

    값이 달라졌을 때만 상세 시간표를 조회한다. 극장사마다 모양이 다르지만
    watcher 는 같은지 다른지만 보므로 상관없다.

    dates_only 는 '열린 날짜만 보면 되는 지점'을 위한 것이다. CGV 는 평소
    특별관 현황과 열린 날짜를 각각 1건씩 조회하는데, 날짜만 감시하는
    지점이면 앞쪽은 필요 없다. 요청이 2건에서 1건으로 줄어든다.
    """
    if is_megabox(site):
        return megabox_api.get_gate(code(site))
    if dates_only:
        return {"screens": {}, "dates": cgv_api.get_open_dates(site)}
    # 특별관 현황 요청 하나에 아이맥스·4DX·SCREENX 편수가 전부 담겨 온다.
    # 예전에는 아이맥스만 꺼내 쓰고 나머지를 버렸다. 그러면 이미 열린
    # 날짜에 4DX 로 새 영화가 끼어드는 것을 게이트가 못 잡아서, 정기 전체
    # 스캔(기본 30회마다) 때까지 알림이 늦었다. 버리지 말고 전부 본다.
    # 요청 수는 그대로다. (일반관은 이 목록에 없어서 여전히 전체 스캔 몫)
    # 특별관 조회와 열린날짜 조회는 각각 따로 실패한다. 실제로 특별관
    # 쪽만 403 이 나는 일이 잦다. 둘을 한 덩어리로 묶어 같이 죽이면,
    # 멀쩡히 되는 날짜 감시(듄3 12/16)까지 그 지점에서 통째로 멈춘다.
    # 그래서 특별관 실패는 '모름'(None)으로 삼키고 날짜는 살린다.
    # 날짜 조회가 실패하면 그건 그대로 올린다. 그 지점은 볼 게 없다.
    try:
        screens = {s["comCdvalNm"]: str(s.get("schdCnt", "0"))
                   for s in cgv_api.get_special_screens(site)
                   if s.get("comCdvalNm")}
    except cgv_api.CloudflareBlocked:
        screens = None
    return {
        "screens": screens,
        "dates": cgv_api.get_open_dates(site),
    }


def schedules(site, ymd):
    """그 지점 그 날짜의 회차 목록. 두 극장사 모두 CGV 필드명으로 돌려준다."""
    if is_megabox(site):
        return megabox_api.get_schedules(code(site), ymd)
    return cgv_api.get_schedules(site, ymd)


def jitter(site):
    if is_megabox(site):
        megabox_api._jitter()
    else:
        cgv_api._jitter()


CGV_BOOK_URL = "https://cgv.co.kr/cnm/movieBook"


def booking_url(site, site_nm):
    """예매 화면 웹링크. CGV 주소는 지금까지 쓰던 것과 같아야 한다."""
    if is_megabox(site):
        return megabox_api.booking_url(code(site))
    return "{}/cinema?siteNo={}&siteNm={}".format(
        CGV_BOOK_URL, site, urllib.parse.quote(site_nm))


# 사용자가 적은 상영관 이름을 각 극장사의 표기로 맞춘다.
# 앞쪽은 CGV 로 쓰던 것 그대로. 뒤에 메가박스 특별관을 더했다.
SCREEN_ALIASES = {
    "IMAX": "아이맥스", "imax": "아이맥스", "Imax": "아이맥스",
    "아이맥스": "아이맥스",
    "4DX": "4DX", "4dx": "4DX",
    "SCREENX": "SCREENX", "screenx": "SCREENX", "ScreenX": "SCREENX",
    "일반": "일반", "일반관": "일반",

    # 메가박스. megabox_api.SCREEN_KINDS 가 회차에 넣는 이름과 맞아야 한다.
    "돌비": "돌비시네마", "돌비시네마": "돌비시네마",
    "DOLBY": "돌비시네마", "dolby": "돌비시네마", "DBC": "돌비시네마",
    "돌비비전": "돌비비전", "DVA": "돌비비전",
    "돌비애트모스": "돌비애트모스", "애트모스": "돌비애트모스",
    "MX": "돌비애트모스",
    "MX4D": "MX4D", "mx4d": "MX4D",
    "LED": "LED", "led": "LED", "LUMINEON": "LED",
    "리클라이너": "리클라이너", "RCL": "리클라이너",
    "부티크": "부티크", "TBQ": "부티크",
    "컴포트": "컴포트", "CFT": "컴포트",
}
