# ADR-0007 向量后端：memory / pgvector / Milvus 三种实现

## 背景
面试高频问"向量库选型"。原实现只有 pgvector（768/1024 维）与进程内哈希向量，
没有独立向量库，也讲不清 HNSW/IVF_FLAT 的取舍。

## 决策
新增 `agent/rag/vector_backends/`：统一 `add/search/count/clear` 接口，三种后端：
- `memory`：余弦线性扫描，离线默认，CI 可跑；
- `pgvector`：复用 Postgres 扩展，表按维度分（`knowledge_vectors_1024`）；
- `milvus`：HNSW 索引 + COSINE，compose `milvus` profile 起 standalone（etcd+MinIO）。

切换只改 `SECOPS_VECTOR_STORE`；`create_backend()` 配置缺失时抛
`VectorBackendUnavailable`，**不静默降级**（避免"以为在用 Milvus"）。

## 取舍
- 小语料（16 条手册）memory 足够且零依赖，Milvus 的价值在数据量与并发；
- Milvus 依赖重（pymilvus + 三个容器），测试默认 skip，真实集成需 env；
- pgvector 保留：已有 768/1024 维验证与 pgvector 0.8.7 实测。

## 边界
不做分布式 Milvus 集群、不实现多副本/一致性调优；检索评测只跑 22 条种子 query。

## 验证
`tests/test_vector_backends.py`（memory 读写/维度校验/注册表/缺失依赖失败），
`docs/开发方案-v2.md` S3.4b，compose `milvus` profile。
