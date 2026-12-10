"use client";

import { ChangeEvent, useRef, useState } from "react";
import styles from "./page.module.css";

type Category =
  | "企业环境"
  | "产品资料"
  | "生产设备"
  | "生产工艺"
  | "资质证书"
  | "其他资料";

type LocalItem = {
  id: string;
  name: string;
  size: string;
  category: Category;
  createdAt: string;
  kind: "image" | "document" | "other";
  description: string;
};

const categories: Category[] = [
  "企业环境",
  "产品资料",
  "生产设备",
  "生产工艺",
  "资质证书",
  "其他资料",
];

function formatSize(bytes: number) {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function fileKind(file: File): LocalItem["kind"] {
  if (file.type.startsWith("image/")) return "image";
  if (file.type === "application/pdf" || file.type.includes("officedocument")) {
    return "document";
  }
  return "other";
}

export default function DataCollectorPage() {
  const cameraRef = useRef<HTMLInputElement>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [category, setCategory] = useState<Category>("企业环境");
  const [description, setDescription] = useState("");
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [items, setItems] = useState<LocalItem[]>([]);
  const [notice, setNotice] = useState("");

  function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (file) {
      setSelectedFile(file);
      setNotice("");
    }
    event.target.value = "";
  }

  function addToList() {
    if (!selectedFile) {
      setNotice("请先拍照或选择一个文件。");
      return;
    }

    const item: LocalItem = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      name: selectedFile.name,
      size: formatSize(selectedFile.size),
      category,
      createdAt: new Intl.DateTimeFormat("zh-CN", {
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date()),
      kind: fileKind(selectedFile),
      description: description.trim(),
    };

    setItems((current) => [item, ...current]);
    setSelectedFile(null);
    setDescription("");
    setNotice("已加入本机待提交列表。当前页面为前端原型，尚未连接服务器。");
  }

  function removeItem(id: string) {
    setItems((current) => current.filter((item) => item.id !== id));
  }

  return (
    <main className={styles.appShell}>
      <header className={styles.topbar}>
        <a className={styles.brand} href="/" aria-label="返回 GNB 首页">
          <span className={styles.brandMark}>G</span>
          <span>
            <strong>GNB</strong>
            <small>DATA COLLECTOR</small>
          </span>
        </a>
        <span className={styles.account}>
          <span className={styles.avatar}>员</span>
          <span>员工端</span>
        </span>
      </header>

      <div className={styles.content}>
        <section className={styles.welcome}>
          <div>
            <p className={styles.kicker}>企业资料采集</p>
            <h1>把现场资料，<br />轻松交给企业。</h1>
            <p className={styles.intro}>拍一张、选一个文件，再补充简单说明。</p>
          </div>
          <div className={styles.privateMark}>
            <span className={styles.lockIcon} aria-hidden="true">▣</span>
            <span>企业私有</span>
          </div>
        </section>

        <section className={styles.uploadCard} aria-labelledby="upload-title">
          <div className={styles.sectionHeading}>
            <div>
              <p className={styles.step}>01 / 新增资料</p>
              <h2 id="upload-title">上传资料</h2>
            </div>
            <span className={styles.optional}>支持图片、PDF 等文件</span>
          </div>

          <input
            ref={cameraRef}
            className={styles.hiddenInput}
            type="file"
            accept="image/*"
            capture="environment"
            onChange={handleFileChange}
            aria-label="使用手机相机拍摄"
          />
          <input
            ref={fileRef}
            className={styles.hiddenInput}
            type="file"
            accept="image/*,.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx"
            onChange={handleFileChange}
            aria-label="从手机选择文件"
          />

          <div className={styles.actionGrid}>
            <button
              className={styles.cameraButton}
              type="button"
              onClick={() => cameraRef.current?.click()}
            >
              <span className={styles.actionIcon} aria-hidden="true">◎</span>
              <strong>拍照采集</strong>
              <small>打开手机相机</small>
            </button>
            <button
              className={styles.fileButton}
              type="button"
              onClick={() => fileRef.current?.click()}
            >
              <span className={styles.actionIcon} aria-hidden="true">＋</span>
              <strong>选择文件</strong>
              <small>图片、PDF、办公文档</small>
            </button>
          </div>

          {selectedFile && (
            <div className={styles.selectedFile}>
              <span className={styles.fileGlyph} aria-hidden="true">
                {selectedFile.type.startsWith("image/") ? "▧" : "▤"}
              </span>
              <span className={styles.selectedMeta}>
                <strong>{selectedFile.name}</strong>
                <small>{formatSize(selectedFile.size)} · 已选择</small>
              </span>
              <button
                className={styles.removeSelected}
                type="button"
                onClick={() => setSelectedFile(null)}
                aria-label="移除已选择文件"
              >
                ×
              </button>
            </div>
          )}

          <div className={styles.formBlock}>
            <label className={styles.fieldLabel}>资料分类</label>
            <div className={styles.categoryGrid}>
              {categories.map((item) => (
                <button
                  key={item}
                  type="button"
                  className={item === category ? styles.categoryActive : styles.category}
                  aria-pressed={item === category}
                  onClick={() => setCategory(item)}
                >
                  {item}
                </button>
              ))}
            </div>
          </div>

          <div className={styles.formBlock}>
            <label className={styles.fieldLabel} htmlFor="description">
              简单描述 <span>选填</span>
            </label>
            <textarea
              id="description"
              className={styles.description}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
              placeholder="例如：3 号车间的数控加工设备，拍摄于今天上午。"
              rows={3}
              maxLength={300}
            />
            <div className={styles.characterCount}>{description.length}/300</div>
          </div>

          <button className={styles.submitButton} type="button" onClick={addToList}>
            加入待提交资料
            <span aria-hidden="true">→</span>
          </button>
          {notice && (
            <p className={styles.notice} role="status">
              {notice}
            </p>
          )}
        </section>

        <section className={styles.listSection} aria-labelledby="list-title">
          <div className={styles.sectionHeading}>
            <div>
              <p className={styles.step}>02 / 本机列表</p>
              <h2 id="list-title">待提交资料 <span className={styles.count}>{items.length}</span></h2>
            </div>
            <span className={styles.localOnly}>仅当前页面演示</span>
          </div>

          {items.length === 0 ? (
            <div className={styles.emptyState}>
              <span className={styles.emptyIcon} aria-hidden="true">▱</span>
              <strong>还没有添加资料</strong>
              <p>拍摄现场照片，或从手机选择已有文件。</p>
            </div>
          ) : (
            <ul className={styles.itemList}>
              {items.map((item) => (
                <li className={styles.item} key={item.id}>
                  <span className={styles.itemIcon} aria-hidden="true">
                    {item.kind === "image" ? "▧" : item.kind === "document" ? "▤" : "⌁"}
                  </span>
                  <span className={styles.itemInfo}>
                    <strong>{item.name}</strong>
                    <small>{item.category} · {item.size} · {item.createdAt}</small>
                    {item.description && <small className={styles.itemDescription}>{item.description}</small>}
                  </span>
                  <button
                    className={styles.deleteButton}
                    type="button"
                    onClick={() => removeItem(item.id)}
                    aria-label={`移除 ${item.name}`}
                  >
                    移除
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>

        <aside id="privacy" className={styles.privacyNote}>
          <span aria-hidden="true">◇</span>
          <p><strong>资料由企业掌控</strong><br />本页面展示的是采集端交互原型。正式版本会在企业授权范围内存储和共享资料。</p>
        </aside>
      </div>

      <nav className={styles.bottomNav} aria-label="底部导航">
        <a className={styles.navActive} href="#upload-title">
          <span aria-hidden="true">＋</span>
          <small>采集资料</small>
        </a>
        <a href="#list-title">
          <span aria-hidden="true">▤</span>
          <small>待提交</small>
        </a>
        <a href="#privacy">
          <span aria-hidden="true">○</span>
          <small>我的</small>
        </a>
      </nav>
    </main>
  );
}
