# =============================================================================
# NETFLIX RECOMMENDER — FastAPI Backend
# Run with:  uvicorn backend:app --reload --port 8000
# =============================================================================

import time, json, pickle, os
from typing import Optional

import numpy as np
import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.preprocessing import normalize
from pydantic import BaseModel

# ─────────────────────────────────────────────────────────────
# APP SETUP
# ─────────────────────────────────────────────────────────────
app = FastAPI(
    title       = "CineMatch — Netflix Recommender API",
    description = "Content-based recommendation engine using NLP clustering",
    version     = "1.0.0",
)

# Allow all origins (restrict in production!)
app.add_middleware(
    CORSMiddleware,
    allow_origins     = ["*"],
    allow_credentials = True,
    allow_methods     = ["*"],
    allow_headers     = ["*"],
)

# ─────────────────────────────────────────────────────────────
# LOAD ARTIFACTS ON STARTUP
# ─────────────────────────────────────────────────────────────
ARTIFACTS_DIR = "outputs"   # same folder structure as the pipeline

class Store:
    X             : np.ndarray = None
    df            : pd.DataFrame = None
    title_to_idx  : dict = {}
    metrics       : dict = {}

store = Store()

@app.on_event("startup")
def load_artifacts():
    print("⏳ Loading model artifacts…")
    try:
        store.X  = np.load(f"{ARTIFACTS_DIR}/features/tfidf_svd_matrix.npy")
        store.df = pd.read_csv(f"{ARTIFACTS_DIR}/clustering/df_with_clusters.csv")

        metrics_path = f"{ARTIFACTS_DIR}/clustering/metrics.json"
        if os.path.exists(metrics_path):
            with open(metrics_path) as f:
                store.metrics = json.load(f)

        # Build lookup (case-insensitive)
        store.title_to_idx = {
            t.lower(): i for i, t in enumerate(store.df["title"].fillna(""))
        }

        print(f"✅ Loaded {len(store.df):,} titles · {store.X.shape[1]} features")
    except FileNotFoundError as e:
        print(f"❌ Missing artifact: {e}")
        print("   Run the ML pipeline first (01→03 scripts), then restart the server.")

# ─────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────

def _resolve_title(title: str):
    """Return (idx, matched_title) or raise HTTPException."""
    tl = title.lower().strip()

    # Exact match
    if tl in store.title_to_idx:
        idx = store.title_to_idx[tl]
        return idx, store.df.iloc[idx]["title"]

    # Partial / contains match
    matches = [(k, v) for k, v in store.title_to_idx.items() if tl in k]
    if not matches:
        raise HTTPException(
            status_code=404,
            detail=f"Title '{title}' not found. Use /search to browse available titles."
        )

    # Best partial: prefer starts-with, else first contains
    starts = [(k,v) for k,v in matches if k.startswith(tl)]
    chosen = (starts or matches)[0]
    return chosen[1], store.df.iloc[chosen[1]]["title"]


def _recommend(idx: int, top_n: int,
               same_cluster: bool, same_type: bool) -> tuple[list, float]:
    """Core cosine similarity search. Returns (rows_list, elapsed_ms)."""
    t0 = time.perf_counter()

    query_vec = store.X[idx].reshape(1, -1)
    pool      = list(range(len(store.df)))

    if same_cluster:
        c    = int(store.df.iloc[idx]["cluster_kmeans"])
        pool = store.df[store.df["cluster_kmeans"] == c].index.tolist()

    if same_type:
        t    = store.df.iloc[idx]["type"]
        pool = [i for i in pool if store.df.iloc[i]["type"] == t]

    pool = [i for i in pool if i != idx]
    if not pool:
        return [], 0.0

    sims    = cosine_similarity(query_vec, store.X[pool])[0]
    top_loc = np.argsort(sims)[::-1][:top_n]
    top_idx = [pool[i] for i in top_loc]
    top_sim = sims[top_loc]

    rows = []
    for gi, si in zip(top_idx, top_sim):
        row = store.df.iloc[gi]
        rows.append({
            "title"       : str(row.get("title", "")),
            "type"        : str(row.get("type", "")),
            "listed_in"   : str(row.get("listed_in", "")),
            "director"    : str(row.get("director", "")),
            "cast"        : str(row.get("cast", "")),
            "country"     : str(row.get("country", "")),
            "release_year": _safe_int(row.get("release_year")),
            "rating"      : str(row.get("rating", "")),
            "description" : str(row.get("description", "")),
            "cluster"     : _safe_int(row.get("cluster_kmeans")),
            "similarity"  : round(float(si), 4),
        })

    elapsed = round((time.perf_counter() - t0) * 1000, 1)
    return rows, elapsed


def _safe_int(val):
    try: return int(val)
    except: return None


# ─────────────────────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────────────────────

@app.get("/", tags=["Health"])
def root():
    """Health check."""
    return {
        "status"  : "ok",
        "service" : "CineMatch Netflix Recommender API",
        "titles"  : len(store.df) if store.df is not None else 0,
    }


@app.get("/stats", tags=["Info"])
def stats():
    """Return dataset + model statistics."""
    if store.df is None:
        raise HTTPException(503, "Model not loaded")

    return {
        "total_titles" : len(store.df),
        "n_clusters"   : int(store.df["cluster_kmeans"].nunique()),
        "movies"       : int((store.df["type"] == "Movie").sum()),
        "tv_shows"     : int((store.df["type"] == "TV Show").sum()),
        "silhouette"   : store.metrics.get("silhouette"),
        "davies_bouldin": store.metrics.get("davies_bouldin"),
        "calinski_harabasz": store.metrics.get("calinski_harabasz"),
    }


@app.get("/titles", tags=["Info"])
def get_titles(q: Optional[str] = Query(None, description="Filter by partial title")):
    """Return all titles (optionally filtered) for autocomplete."""
    if store.df is None:
        raise HTTPException(503, "Model not loaded")

    df = store.df
    if q:
        df = df[df["title"].str.lower().str.contains(q.lower(), na=False)]

    return {
        "titles": df[["title", "type"]].fillna("").rename(
            columns={"title":"title","type":"type"}
        ).to_dict(orient="records")
    }


@app.get("/recommend", tags=["Recommend"])
def recommend(
    title        : str  = Query(..., description="Title to find similar content for"),
    top_n        : int  = Query(10,  ge=1, le=50, description="Number of results"),
    same_cluster : bool = Query(False, description="Restrict to same cluster"),
    same_type    : bool = Query(False, description="Restrict to same content type"),
):
    """
    Return the top-N most similar Netflix titles using cosine similarity
    over the LSA feature space.
    """
    if store.df is None:
        raise HTTPException(503, "Model artifacts not loaded. Run the ML pipeline first.")

    idx, matched = _resolve_title(title)
    recs, elapsed = _recommend(idx, top_n, same_cluster, same_type)

    query_row = store.df.iloc[idx]
    genres = [g.strip() for g in str(query_row.get("listed_in","")).split(",") if g.strip()]

    return {
        "query_title"   : matched,
        "query_cluster" : _safe_int(query_row.get("cluster_kmeans")),
        "query_type"    : str(query_row.get("type","")),
        "query_genres"  : genres,
        "elapsed_ms"    : elapsed,
        "recommendations": recs,
    }


@app.get("/search", tags=["Info"])
def search(q: str = Query(..., min_length=2)):
    """Search titles by partial name."""
    if store.df is None:
        raise HTTPException(503, "Model not loaded")

    hits = store.df[store.df["title"].str.lower().str.contains(q.lower(), na=False)]
    return {
        "query"  : q,
        "count"  : len(hits),
        "results": hits[["show_id","title","type","listed_in","release_year","rating"]]
                   .fillna("").head(20).to_dict(orient="records")
    }


@app.get("/title/{show_id}", tags=["Info"])
def title_detail(show_id: str):
    """Get full metadata for a single title by show_id."""
    if store.df is None:
        raise HTTPException(503, "Model not loaded")

    row = store.df[store.df["show_id"] == show_id]
    if row.empty:
        raise HTTPException(404, f"show_id '{show_id}' not found")

    return row.fillna("").iloc[0].to_dict()


@app.get("/cluster/{cluster_id}", tags=["Clusters"])
def cluster_titles(
    cluster_id : int,
    limit      : int = Query(20, ge=1, le=100),
):
    """Get all titles in a specific cluster."""
    if store.df is None:
        raise HTTPException(503, "Model not loaded")

    sub = store.df[store.df["cluster_kmeans"] == cluster_id]
    if sub.empty:
        raise HTTPException(404, f"Cluster {cluster_id} not found")

    genres = (
        sub["listed_in"].dropna()
        .str.split(",").explode().str.strip()
        .value_counts().head(5).index.tolist()
    )

    return {
        "cluster_id"  : cluster_id,
        "total"       : len(sub),
        "top_genres"  : genres,
        "type_split"  : sub["type"].value_counts().to_dict(),
        "titles"      : sub[["show_id","title","type","listed_in","release_year","rating"]]
                        .fillna("").head(limit).to_dict(orient="records"),
    }


@app.get("/analytics", tags=["Analytics"])
def analytics():
    """Aggregated analytics for the dashboard."""
    if store.df is None:
        raise HTTPException(503, "Model not loaded")

    df = store.df

    # Top countries
    countries = (
        df["country"].dropna().str.split(",").explode()
        .str.strip().value_counts().head(10).to_dict()
    )

    # Type split
    type_split = df["type"].value_counts().to_dict()

    # Top ratings
    ratings = df["rating"].value_counts().head(10).to_dict()

    # Top genres
    genres = (
        df["listed_in"].dropna().str.split(",").explode()
        .str.strip().value_counts().head(10).to_dict()
    )

    # Content per year
    year_counts = df["year_added"].dropna().astype(int).value_counts().sort_index().to_dict()

    # Cluster sizes
    cluster_sizes = df["cluster_kmeans"].value_counts().sort_index().to_dict()

    return {
        "total_titles"  : len(df),
        "n_clusters"    : int(df["cluster_kmeans"].nunique()),
        "type_split"    : type_split,
        "top_countries" : countries,
        "top_ratings"   : ratings,
        "top_genres"    : genres,
        "year_counts"   : {str(k): v for k, v in year_counts.items()},
        "cluster_sizes" : {str(k): v for k, v in cluster_sizes.items()},
        **store.metrics,
    }


# ─────────────────────────────────────────────────────────────
# RUN (dev mode)
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run("backend:app", host="0.0.0.0", port=8000, reload=True)
