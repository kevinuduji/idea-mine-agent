-- Tighter title filters after the second Scholar run:
--  * Hormozi: "video" and "brand" matched "A Video to Watch if You're Ambitious" and "the Brand I Love Most",
--    which aren't about content. Keep content, social media and personal brand episodes.
--  * Ali Abdaal's podcast is mostly him interviewing guests (2 episodes, 28,000 words, 1 claim of his own), so only
--    episodes about YouTube or content, where he shares his own approach, are read. His newsletter is unchanged.
update public.scholar_sources
   set title_filter = '(content|hook|viral|audience|social media|youtube|tiktok|instagram|\bshorts?\b|\breels?\b|personal brand|attention|creator|follower|\bads?\b|\bleads?\b|\bposts?\b|\bposting\b)'
 where url = 'https://rss2.flightcast.com/zz5nwp81tktx53wb8fw6qq7j.xml';

update public.scholar_sources
   set title_filter = '(youtube|content|tiktok|instagram|\bshorts?\b|\breels?\b|video|hook|viral|audience|creator|my team)',
       notes = 'Mostly interviews where Ali is the host, so only episodes about YouTube or content are read'
 where url = 'https://feeds.transistor.fm/deep-dive-with-ali-abdaal';
