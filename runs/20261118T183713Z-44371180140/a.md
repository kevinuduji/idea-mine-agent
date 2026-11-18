# Probe a (2026-11-18T18:35:11Z)

- Egress: 20.171.123.144 AS8075 Microsoft Corporation Phoenix, US
- yt-dlp 2026.10.26, Python 3.12.16, 2 CPUs, image ubuntu26
- Blocked: False | metadata True | media True | listing True

| check | ok | sec | note |
|---|---|---|---|
| egress_ip | yes | 0.07 | {"ip": "20.171.123.144", "org": "AS8075 Microsoft Corporation", "city": "Phoenix", "region": "Arizona", "country": "US"} |
| oembed:v1 | yes | 0.26 | {"status": 200, "author": null, "has_thumbnail": false, "title_chars": 0} |
| page_requests:v1 | yes | 0.51 | {"status": 200, "final_url": "https://www.tiktok.com/@6ixncxrlo/video/7645893734315379999", "html_bytes": 409213, "has_rehydration": true, "statusCode |
| page_curl_cffi:v1 | yes | 0.48 | {"status": 200, "final_url": "https://www.tiktok.com/@6ixncxrlo/video/7645893734315379999", "html_bytes": 407321, "has_rehydration": true, "statusCode |
| ytdlp_info:v1 | yes | 0.92 | {"id": "7645893734315379999", "uploader": "6ixncxrlo", "duration": 9, "views": 8600000, "likes": 1100000, "comments": 3206, "reposts": 24700, "saves": |
| thumbnail:v1 | yes | 0.22 | {"status": 200, "content_type": "image/jpeg", "bytes": 38432, "size": [540, 960], "webp_360_bytes": 7516, "expires_param": true} |
| captions:v1 | yes | 0.0 | {"available": false} |
| oembed:v2 | yes | 0.12 | {"status": 200, "author": null, "has_thumbnail": false, "title_chars": 0} |
| page_requests:v2 | yes | 0.53 | {"status": 200, "final_url": "https://www.tiktok.com/@careercoachmandy/video/7667696605880995102", "html_bytes": 404480, "has_rehydration": true, "sta |
| page_curl_cffi:v2 | yes | 0.61 | {"status": 200, "final_url": "https://www.tiktok.com/@careercoachmandy/video/7667696605880995102", "html_bytes": 418545, "has_rehydration": true, "sta |
| ytdlp_info:v2 | yes | 0.5 | {"id": "7667696605880995102", "uploader": "careercoachmandy", "duration": 93, "views": 1300000, "likes": 250500, "comments": 3343, "reposts": 14900, " |
| thumbnail:v2 | yes | 0.23 | {"status": 200, "content_type": "image/jpeg", "bytes": 74228, "size": [540, 960], "webp_360_bytes": 15370, "expires_param": true} |
| captions:v2 | yes | 0.0 | {"available": false} |
| oembed:v3 | yes | 0.11 | {"status": 200, "author": null, "has_thumbnail": false, "title_chars": 0} |
| page_requests:v3 | yes | 0.44 | {"status": 200, "final_url": "https://www.tiktok.com/@gmoney.learns/video/7697059588423699743", "html_bytes": 405321, "has_rehydration": true, "status |
| page_curl_cffi:v3 | yes | 0.62 | {"status": 200, "final_url": "https://www.tiktok.com/@gmoney.learns/video/7697059588423699743", "html_bytes": 405497, "has_rehydration": true, "status |
| ytdlp_info:v3 | yes | 0.5 | {"id": "7697059588423699743", "uploader": "gmoney.learns", "duration": 90, "views": 758100, "likes": 124500, "comments": 268, "reposts": 7038, "saves" |
| thumbnail:v3 | yes | 0.15 | {"status": 200, "content_type": "image/jpeg", "bytes": 50767, "size": [540, 960], "webp_360_bytes": 9956, "expires_param": true} |
| captions:v3 | yes | 0.0 | {"available": false} |
| ytdlp_download:d1 | yes | 0.91 | {"bytes": 777541, "ext": ".mp4", "format_id": "bytevc1_1080p_683477-1", "height": 1920, "path": "/tmp/probe-media/7645893734315379999.mp4", "duration" |
| ytdlp_download:d2 | yes | 1.02 | {"bytes": 8338636, "ext": ".mp4", "format_id": "bytevc1_1080p_715194-1", "height": 1920, "path": "/tmp/probe-media/7667696605880995102.mp4", "duration |
| short_link | yes | 0.83 | {"status": 200, "final_url": "https://www.tiktok.com/@otai_studyy/video/7627456126849748242"} |
| ytdlp_profile:@6ixncxrlo | yes | 1.01 | {"entries": 10, "first_ids": ["7708594391107030303", "7704173925369908511", "7701840893006925087"], "has_views": 10} |
| profile_page:@6ixncxrlo | yes | 0.43 | {"status": 200, "statusCode": 0, "followers": 46200, "videos": 257, "has_secUid": true} |
| ytdlp_profile:@careercoachmandy | yes | 0.77 | {"entries": 10, "first_ids": ["7704425677424004382", "7704422483704827166", "7704419100079983902"], "has_views": 10} |
| profile_page:@careercoachmandy | yes | 0.34 | {"status": 200, "statusCode": 0, "followers": 192500, "videos": 1725, "has_secUid": true} |
| ytdlp_profile:@yahbez_ | yes | 0.79 | {"entries": 10, "first_ids": ["7705458900593544479", "7704063189205519647", "7703803652917513502"], "has_views": 10} |
| profile_page:@yahbez_ | yes | 0.34 | {"status": 200, "statusCode": 0, "followers": 20500, "videos": 701, "has_secUid": true} |
| playwright_profile:@6ixncxrlo | NO | 15.08 | RuntimeError: page loaded but no videos (captcha=False, title='Giancarlo (@6ixncxrlo) / TikTok', api_hits=2, codes=['unparsable:Expecting value: line  |
| playwright_hashtag:#productivity | yes | 14.16 | {"api_hits": 2, "api_items": 60, "api_status_codes": [0, 0], "status": 200, "title": "#productivity / TikTok", "final_url": "https://www.tiktok.com/ta |
| playwright_video:v1 | yes | 8.22 | {"api_hits": 0, "api_items": 0, "api_status_codes": [], "status": 200, "title": "Log in / TikTok", "final_url": "https://www.tiktok.com/@6ixncxrlo/vid |
| page_requests:v1_repeat | yes | 0.69 | {"status": 200, "final_url": "https://www.tiktok.com/@6ixncxrlo/video/7645893734315379999", "html_bytes": 408787, "has_rehydration": true, "statusCode |
| whisper:small | NO | 5.47 | TypeError: open() got an unexpected keyword argument 'metadata_errors' |
| whisper:base | NO | 2.12 | TypeError: open() got an unexpected keyword argument 'metadata_errors' |
