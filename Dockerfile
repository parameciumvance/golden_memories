# 生產映像檔：給 VPS 常駐部署用。對局狀態存在單一行程記憶體（見 openspec design 決策 7），
# MUST 以單一 uvicorn 行程運作，不可多 worker／多 replica。
# 基底映像檔釘 digest（標籤會移動）；升級由 Dependabot 開 PR。鏡像 ../gash_card_battle。
FROM python:3.14-slim@sha256:9aaa474097d094040649f2162a627c0049b408f52138d980916788d80f04802f

WORKDIR /app

# 相依依 lock 檔安裝：版本與 hash 固定，hash 不符就建置失敗。
# lock 檔由 pyproject.toml 產生（見 README「更新相依套件」）。
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY pyproject.toml ./
COPY src/ ./src/
COPY frontend/ ./frontend/
COPY data/ ./data/

# 必須是 editable 安裝：src/golden/paths.py 用 __file__ 相對路徑往上推算 repo 根目錄
# 以定位 frontend/、data/，非 editable 安裝會把檔案複製進 site-packages 而算錯路徑。
# --no-deps：相依已由 lock 檔裝好；--no-build-isolation：用 lock 檔裡的 setuptools 建置，不另外下載。
RUN pip install --no-cache-dir --no-deps --no-build-isolation -e .

# 版本號：CI 以觸發部署的 tag 名稱傳入（映像檔裡沒有 .git），/api/meta 回報。
ARG GOLDEN_VERSION=dev
ENV GOLDEN_VERSION=$GOLDEN_VERSION

# 卡圖不進映像檔（著作權 + 體積，見 openspec design 決策 6）：由 .dockerignore 排除
# frontend/assets/，執行時以 GOLDEN_ASSETS_DIR 指向掛載的 volume（見 docker-compose.yml）。
EXPOSE 8000

CMD ["uvicorn", "golden.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
