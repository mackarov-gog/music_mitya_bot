import aiohttp


RADIO_API_HOSTS = (
    "https://de1.api.radio-browser.info",
    "https://de2.api.radio-browser.info",
    "https://all.api.radio-browser.info",
)


async def search_radio_stations(query: str, limit: int = 10):
    params = {
        "name": query,
        "limit": limit,
        "hidebroken": "true",
        "order": "clickcount",
        "reverse": "true"
    }

    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for host in RADIO_API_HOSTS:
            try:
                async with session.get(
                    f"{host}/json/stations/search", params=params
                ) as resp:
                    if resp.status == 200:
                        return await resp.json()
            except Exception as e:
                print(f"Ошибка Radio API ({host}): {e}")
    return []
