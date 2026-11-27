## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- When graphify-out/graph.json exists, run `graphify query "<question>"` before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Read raw files only for lines the graph or an earlier read already located. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. When the answer is under a Markdown heading, `graphify section "<heading>"` prints that section's text, so the .md need not be opened. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.

### Bu depoya özel (Meridyen)

- **Uygulamanın asıl kodu `www/index.html`'in içindeki `<script>` bloğunda.** Graphify HTML içini
  ayrıştıramadığı için `scripts/graf_guncelle.sh` o JS'i `.graf-kaynak/index.html.js`'e çıkarıyor;
  satır numaraları `www/index.html` ile **birebir aynı**. Graf bir düğümü
  `.graf-kaynak/index.html.js L13521` diye gösteriyorsa düzenlenecek yer `www/index.html`'in 13521.
  satırıdır. `.graf-kaynak/` üretilmiş bir kopya: **asla düzenleme**.
- **Grafı güncellemek için `graphify update .` değil `scripts/graf_guncelle.sh`** (önce satır içi
  JS'i yeniden çıkarıyor; düz `update` index.html değişikliklerini görmez).
- `graphify-out/` ve `.graf-kaynak/` depoya girmiyor: oturum başlangıcı kancası Graphify'ı (sabit
  sürüm) kurup grafı ~2 sn'de yeniden üretiyor, her commit'ten sonra da git kancası tazeliyor.

### Her değişiklikte iş akışı

1. **Önce:** değişecek yeri ve etkisini graftan bul — `graphify query "<konu>"`,
   `graphify explain "<fonksiyon>"`; bir fonksiyonu değiştireceksen onu çağıranları
   `graphify affected "<fonksiyon>"` ile gör ve hepsini gözden geçir.
2. **Değişiklikten sonra:** `scripts/graf_guncelle.sh` çalıştır, değişen fonksiyonun bağlantılarını
   `graphify explain` ile yeniden kontrol et (yeni çağrı beklendiği gibi görünüyor mu, kopan bağ var mı).
3. Sınamaları çalıştır (scripts/test_*.py, sunucu/sinama/) — graf sınamanın yerini tutmaz.
