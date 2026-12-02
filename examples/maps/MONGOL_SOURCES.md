# The Mongol Empire map sources

The film samples frontiers at selected dates. Fills represent approximate areas of rule or influence, whose character varied across the empire. Dashed lines are schematic campaign directions. Chapter dates identify the events in the story and the map legends identify the frontier snapshots when their dates differ.

## Historical boundaries

The eleven files in `assets/history/` are unchanged GeoJSON extracts from [Borderdrift's Cliopatria import at `2df90c7`](https://github.com/borderdrift-org/borderdrift/tree/2df90c7db0e703a1594712d5ca1fcf59a735e578/data/imports/cliopatria). Borderdrift simplified, trimmed, and rounded the source boundaries. Each file retains Cliopatria’s source date range and attributes. The underlying data are **Cliopatria v0.2.0**, Seshat Global History Databank, [`ad28a69`](https://github.com/Seshat-Global-History-Databank/cliopatria/tree/ad28a691b7c07c1fca89d0e0636d324667d2a258), licensed [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See the [data paper](https://www.nature.com/articles/s41597-025-04516-9) and [Borderdrift's attribution and modification record](https://github.com/borderdrift-org/borderdrift/blob/2df90c7db0e703a1594712d5ca1fcf59a735e578/data/imports/cliopatria/LICENSE.md).

The c. 1250 snapshot shows the extent after the western campaigns. It includes Kyiv and leaves Legnica and Mohi outside the fill. The earlier 1241 atlas snapshot includes Mohi while the campaign was in progress. The c. 1260 snapshot includes the vicinity of Damascus, captured briefly in 1260. The 1279 fill summarizes the extent of Mongol-ruled realms, and the final 1294 snapshots distinguish the four major realms. Separate courts and competing claims had already developed after Möngke's death.

## Event chronology

- Temüjin’s unification of the steppe and the creation of a Mongol empire. [Thomas Allsen, *The Cambridge History of China*](https://www.cambridge.org/core/books/abs/cambridge-history-of-china/rise-of-the-mongolian-empire-and-mongolian-rule-in-north-china/45194CDE5E52D31FF2DEF5FF3D40160F)
- The Jin campaign, capture of Zhongdu in 1215, the 1219 Central Asian invasion, and Genghis Khan’s death in 1227. [Columbia University, Asia for Educators](https://afe.easia.columbia.edu/mongols/conquests/conquests_2c.htm)
- Bukhara and Samarkand in 1220, Kyiv in 1240, and Legnica in 1241. [Cambridge University Press, *Political Culture in the Latin West, Byzantium and the Islamic World*, map 10d](https://assets.cambridge.org/97813165/19769/frontmatter/9781316519769_frontmatter.pdf)
- The Polish and Hungarian campaigns, the battle at Mohi, and the Hungarian invasion of 1241–1242. [Peter Jackson, *The Mongols and the West*](https://www.routledge.com/The-Mongols-and-the-West-1221-1410/Jackson/p/book/9781138848429), [*Numbers in Mongol Warfare*](https://www.cambridge.org/core/books/abs/journal-of-medieval-military-history/numbers-in-mongol-warfare/64725050A1EFB44FEE4FD9FB5F4D76AB), [*Hippophagy in medieval Hungary*](https://www.cambridge.org/core/journals/antiquity/article/hippophagy-in-medieval-hungary-a-quantitative-analysis/F5519DCCAD6B2EFEF6797392AF034C42)
- Hülegü’s capture of Baghdad and the Yuan, Golden Horde, Chagatai, and Ilkhanid realms. [The Metropolitan Museum of Art, *The Legacy of Genghis Khan*](https://www.metmuseum.org/essays/the-legacy-of-genghis-khan)
- Möngke’s death in 1259, rival courts, and Mongol rule under Kublai. [Columbia University, Asia for Educators](https://afe.easia.columbia.edu/mongols/pop/genghis/seated_pop.htm), [Thomas Allsen, *Culture and Conquest in Mongol Eurasia*](https://assets.cambridge.org/97805216/33840/excerpt/9780521633840_excerpt.pdf)
- The Yuan proclamation in 1271, Hangzhou’s surrender in 1276, and the Southern Song’s defeat at Yamen in 1279. [Smithsonian National Museum of Asian Art](https://asia-archive.si.edu/learn/for-educators/teaching-china-with-the-smithsonian/explore-by-dynasty/yuan-dynasty/), [Stephen Owen, *An Anthology of Chinese Literature*](https://sowen.scholars.harvard.edu/sites/g/files/omnuum3386/files/sowen/files/owen_stephen_-_an_anthology_of_chinese_literature_-_beginnings_to_1911.pdf), [University of Chicago, Fan thesis excerpt](https://knowledge.uchicago.edu/record/3356/files/Fan_uchicago_0330D_15898.pdf)

## Narration and captions

`mongol-empire-narration.json` holds the English script and the start time of each passage. The renderer interpolates between dated snapshots. Use your own voice recording if you want to add narration.
