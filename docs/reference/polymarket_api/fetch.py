import concurrent.futures,subprocess,pathlib,datetime
root=pathlib.Path(__file__).parent
pages={"01-trades":"api-reference/feeds/list-trades.md","02-prices-history":"api-reference/markets/get-a-tokens-price-history.md","03-data-api-overview":"api-reference/data-api/overview.md","04-resolutions":"api-reference/markets/get-resolution-state.md","05-tokens":"api-reference/markets/look-up-tokens.md","06-positions":"api-reference/wallet/list-positions-for-a-user-or-market.md","07-events-keyset":"api-reference/events/list-events-keyset-pagination.md","08-event-by-id":"api-reference/events/get-event-by-id.md","09a-series":"api-reference/series/list-series.md","09b-sports":"api-reference/sports/get-sports-metadata-information.md","10-rate-limits":"api-reference/rate-limits.md","14-v1-to-v2-migration":"migrate/data-api-v1-to-v2.md","15-data-freshness":"api-reference/service/get-data-freshness.md"}
def fetch(item):
 name,path=item; url="https://docs.polymarket.com/"+path
 r=subprocess.run(["curl","-fLsS",url],capture_output=True,text=True,check=True)
 (root/(name+".md")).write_text("Source: "+url+"\n\nRetrieved (UTC): "+datetime.datetime.now(datetime.timezone.utc).isoformat()+"\n\n"+r.stdout)
 return name,len(r.stdout)
with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
 for result in ex.map(fetch,pages.items()): print(result)
