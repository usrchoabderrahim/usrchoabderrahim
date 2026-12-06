<picture>
  <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/generated/hero-dark-phone.svg">
  <source media="(max-width: 600px)" srcset="assets/generated/hero-light-phone.svg">
  <img src="assets/banner.webp" alt="Abderrahim Chokri, AI engineer working on LLM apps, RAG and agents. Animated banner: a 3D space of document embeddings where a query arrives and lines reach out to the six passages it retrieves." width="100%">
</picture>

## About

- Master's student in Artificial Intelligence and Digital Computing.
- I started in full-stack and mobile (React, Vue, Next.js, Laravel, Flutter), so I ship the whole product: the model, the API around it and the interface people use.
- I work on LLM applications: retrieval, agents, evaluation, and the checks that make an answer trustworthy.
- [LinkedIn](https://linkedin.com/in/abderrahim-chokri-320134342)

## Shipping

<picture>
  <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/generated/shipping-dark-phone.svg">
  <source media="(max-width: 600px)" srcset="assets/generated/shipping-light-phone.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/generated/shipping-dark.svg">
  <img src="assets/generated/shipping-light.svg" alt="Shipping activity over the last 30 days: commits, pull requests, repositories and active days, with one cell per day." width="100%">
</picture>

<!-- SHIPPING_LOG:START -->
Every feature I ship from here on is listed here, with its pull request.
<!-- SHIPPING_LOG:END -->

## Featured work

<table>
<tr>
<td width="50%" valign="top">

<a href="https://github.com/usrchoabderrahim/french-law-agentic-rag"><img src="assets/demos/juris-ai.webp" alt="Recording of Juris AI: a question is typed and sent, then the agent's steps check off one by one: question check, planning, corpus search, source verification, answer writing, citation control." width="100%"></a>

### [Juris AI](https://github.com/usrchoabderrahim/french-law-agentic-rag)

Agentic RAG assistant for Moroccan law and regulations written in French. Every claim points to its source passage, and when the evidence is thin it says so. Eight-step agent graph: four LLM steps and four code checks, including a verifier that keeps a sub-answer only when 80% of it is backed by the cited passages.

`Agentic RAG` `BM25 + vectors + reranker` `Django REST + Celery` `React + TypeScript` `180 pytest tests`

<sub>Team project with four teammates. Recording: frontend on its mock backend.</sub>

</td>
<td width="50%" valign="top">

<a href="https://github.com/usrchoabderrahim/my-classroom"><img src="assets/demos/my-classroom.webp" alt="Recording of My Classroom: switching between a topic, a PDF and a project idea, then typing a lesson topic, with the teacher and two AI classmates above." width="100%"></a>

### [My Classroom](https://github.com/usrchoabderrahim/my-classroom)

An AI classroom for any topic, PDF or project idea. A teacher agent plans the lesson and teaches it part by part, checking each answer, while two AI classmates with their own personalities join in. Every message shows the model that answered and its token estimate, and lessons are saved to a private GitHub repo.

`multi-agent personas` `lesson planning` `PDF input` `voice` `token tracking`

</td>
</tr>
<tr>
<td width="50%" valign="top">

### [Deepfake detection](https://github.com/usrchoabderrahim/DeepFakeDetection)

Spotting fake images with frequency features (FFT) fed to a Vision Transformer.

`PyTorch` `timm` `ViT` `FFT features`

</td>
<td width="50%" valign="top">

### [Accident severity](https://github.com/usrchoabderrahim/accident-severity-ai)

Predicting how serious a road accident is from France's 2024 accident records. In progress.

`PyTorch` `pandas` `Kaggle`

</td>
</tr>
</table>

## How I build an LLM app

<picture>
  <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/generated/stack-dark-phone.svg">
  <source media="(max-width: 600px)" srcset="assets/generated/stack-light-phone.svg">
  <source media="(prefers-color-scheme: dark)" srcset="assets/generated/stack-dark.svg">
  <img src="assets/generated/stack-light.svg" alt="How I build an LLM app, in six stages: ingest documents, index them, retrieve with hybrid search and reranking, reason with agent graphs, evaluate with eval sets and citation checks, and ship an API and a UI." width="100%">
</picture>

In Juris AI each of these stages has its own test suite (chunking, BM25, vectors, hybrid search, every agent node), and an eval set of real questions grades the whole pipeline.

## Toolbox

| Area | Stack |
|---|---|
| **AI and ML** | ![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white) ![PyTorch](https://img.shields.io/badge/PyTorch-EE4C2C?style=flat-square&logo=pytorch&logoColor=white) ![NumPy](https://img.shields.io/badge/NumPy-013243?style=flat-square&logo=numpy&logoColor=white) ![pandas](https://img.shields.io/badge/pandas-150458?style=flat-square&logo=pandas&logoColor=white) ![scikit-learn](https://img.shields.io/badge/scikit--learn-F7931E?style=flat-square&logo=scikitlearn&logoColor=white) ![Jupyter](https://img.shields.io/badge/Jupyter-F37626?style=flat-square&logo=jupyter&logoColor=white) |
| **LLMs and retrieval** | ![sentence-transformers](https://img.shields.io/badge/sentence--transformers-0f766e?style=flat-square) ![Qdrant](https://img.shields.io/badge/Qdrant-DC244C?style=flat-square) ![Chroma](https://img.shields.io/badge/Chroma-0f766e?style=flat-square) ![BM25](https://img.shields.io/badge/BM25%20hybrid%20search-0f766e?style=flat-square) ![Agents](https://img.shields.io/badge/agent%20graphs-0f766e?style=flat-square) |
| **Backend** | ![Django](https://img.shields.io/badge/Django%20REST-092E20?style=flat-square&logo=django&logoColor=white) ![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white) ![Celery](https://img.shields.io/badge/Celery-37814A?style=flat-square&logo=celery&logoColor=white) ![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=flat-square&logo=postgresql&logoColor=white) ![Supabase](https://img.shields.io/badge/Supabase-3ECF8E?style=flat-square&logo=supabase&logoColor=white) ![Firebase](https://img.shields.io/badge/Firebase-DD2C00?style=flat-square&logo=firebase&logoColor=white) |
| **Frontend and mobile** | ![TypeScript](https://img.shields.io/badge/TypeScript-3178C6?style=flat-square&logo=typescript&logoColor=white) ![React](https://img.shields.io/badge/React-20232A?style=flat-square&logo=react&logoColor=61DAFB) ![Next.js](https://img.shields.io/badge/Next.js-000000?style=flat-square&logo=nextdotjs&logoColor=white) ![Vue](https://img.shields.io/badge/Vue-4FC08D?style=flat-square&logo=vuedotjs&logoColor=white) ![Flutter](https://img.shields.io/badge/Flutter-02569B?style=flat-square&logo=flutter&logoColor=white) |
| **Shipping** | ![Git](https://img.shields.io/badge/Git-F05032?style=flat-square&logo=git&logoColor=white) ![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-2088FF?style=flat-square&logo=githubactions&logoColor=white) ![pytest](https://img.shields.io/badge/pytest-0A9EDC?style=flat-square&logo=pytest&logoColor=white) |

## Activity

<!-- STATS:START -->
352 contributions in the last year · 15 public repositories · 13-day streak right now (longest this year: 13)
<!-- STATS:END -->

<img src="assets/generated/languages.svg" alt="Bar showing the share of each language in public code" width="100%">

<!-- LANGUAGES:START -->
Languages in public code, by size: Python 43%, TypeScript 37%, Dart 17%, CSS 2%. Notebooks left out.
<!-- LANGUAGES:END -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/usrchoabderrahim/usrchoabderrahim/output/github-snake-dark.svg">
  <img src="https://raw.githubusercontent.com/usrchoabderrahim/usrchoabderrahim/output/github-snake.svg" alt="A snake moving across my contribution graph" width="100%">
</picture>

Recent public work:

<!-- ACTIVITY:START -->
- 2026-12-04 · Pushed to [my-daily-info](https://github.com/usrchoabderrahim/my-daily-info)
- 2026-12-05 · Opened pull request #1 in [industrial-knowledge-assistant](https://github.com/usrchoabderrahim/industrial-knowledge-assistant)
- 2026-12-03 · Pushed to [arabic-poetry](https://github.com/usrchoabderrahim/arabic-poetry)
- 2026-12-03 · Pushed to [french-law-agentic-rag](https://github.com/usrchoabderrahim/french-law-agentic-rag)
- 2026-12-02 · Pushed to [my-classroom](https://github.com/usrchoabderrahim/my-classroom)
- 2026-11-30 · Opened pull request #13 in [french-law-agentic-rag](https://github.com/usrchoabderrahim/french-law-agentic-rag)
<!-- ACTIVITY:END -->

<!-- UPDATED:START -->
<sub>Refreshed 2026-12-06 by a GitHub Action in this repo.</sub>
<!-- UPDATED:END -->
