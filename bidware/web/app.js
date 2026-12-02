/* BidWare 页面。步骤、写法和缺资料的选项都从接口来。 */

const state = {
  meta: null,
  projects: [],
  currentId: "",
  detail: null,
  settings: null,
  imageSettings: null,
  library: null,
  libraryFolder: "",
  libraryText: "",
  libraryHits: [],
  templateEdit: "",
  bidder: null,
  credential: null,
  credentialTab: "",
  recordForm: null,
  panel: "flow",
  duplicate: null,
  dupTimer: 0,
  reject: null,
  rejectTimer: 0,
  rejectFile: "",
  preview: null,
  message: "",
  error: "",
  timer: 0,
  boundId: "",
  tree: [],
  factItems: [],
  picked: "",
  rewriteNote: "",
  wasOutline: false,
  wasFacts: false,
};

function el(tag, attrs, children) {
  const node = document.createElement(tag);
  Object.entries(attrs || {}).forEach(([key, value]) => {
    if (key === "class") node.className = value;
    else if (key.startsWith("on") && typeof value === "function") node.addEventListener(key.slice(2), value);
    else if (value !== false && value != null) node.setAttribute(key, String(value));
  });
  (children || []).forEach((child) => {
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  });
  return node;
}

async function api(path, options) {
  const res = await fetch(path, options);
  const body = await res.json();
  if (!res.ok || !body.ok) throw new Error(body.message || "请求失败");
  return body.data;
}

function steps() {
  return state.meta?.steps || [];
}

function project() {
  return state.detail?.project || null;
}

function modeOf(id) {
  return (state.meta?.modes || []).find((item) => item.id === id);
}

function itemOf(id) {
  return (state.meta?.items || []).find((item) => item.id === id);
}

function stepIndex(id) {
  return steps().findIndex((item) => item.id === id);
}

async function loadBase() {
  state.meta = await api("/api/meta");
  const listed = await api("/api/projects");
  state.projects = listed.items || [];
  state.settings = await api("/api/settings/model");
  state.library = await api("/api/library");
  state.bidder = await api("/api/bidder");
  if (!state.currentId && state.projects[0]) state.currentId = state.projects[0].id;
}

async function loadDetail() {
  if (!state.currentId) {
    state.detail = null;
    state.preview = null;
    return;
  }
  state.detail = await api(`/api/projects/${state.currentId}`);
  syncEditors();
  const running = isRunning();
  if (running && !state.timer) {
    state.timer = window.setTimeout(refreshDetail, 2000);
  }
  const files = project()?.files || [];
  const stillThere = files.some((item) => item.id === state.preview?.id);
  if (!stillThere && files[0]) await loadPreview(files[0].id);
  if (!files.length) state.preview = null;
}

async function refreshDetail() {
  state.timer = 0;
  try {
    await loadDetail();
    render();
  } catch (err) {
    state.error = err.message;
    render();
  }
}

async function loadPreview(fileId) {
  const current = project();
  if (!current) return;
  state.preview = await api(`/api/projects/${current.id}/files/${fileId}/text`);
}

let saveChain = Promise.resolve();

async function saveProject(payload) {
  const run = saveChain.then(async () => {
    const current = project();
    if (!current) return null;
    const saved = await api(`/api/projects/${current.id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    state.detail.project = saved;
    state.projects = state.projects.map((item) => (item.id === saved.id ? { ...item, ...saved } : item));
    return saved;
  });
  saveChain = run.catch(() => null);
  return run;
}

function field(label, node) {
  return el("label", { class: "col" }, [el("span", { class: "muted" }, [label]), node]);
}

function renderNew() {
  const box = document.getElementById("new-box");
  const name = el("input", { type: "text", placeholder: "标书名称" });
  const firstMode = state.meta?.modes?.[0]?.id || "";
  box.replaceChildren(
    name,
    el("button", {
      class: "btn primary",
      type: "button",
      onclick: async () => {
        state.error = "";
        try {
          const created = await api("/api/projects", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ name: name.value, mode: firstMode }),
          });
          state.currentId = created.id;
          state.panel = "flow";
          state.preview = null;
          await loadBase();
          await loadDetail();
          render();
        } catch (err) {
          state.error = err.message;
          render();
        }
      },
    }, ["新建标书"]),
  );
}

function renderList() {
  const list = document.getElementById("project-list");
  list.replaceChildren();
  if (!state.projects.length) {
    list.append(el("p", { class: "muted" }, ["还没有标书"]));
    return;
  }
  state.projects.forEach((item) => {
    const step = steps().find((one) => one.id === item.step);
    list.append(el("button", {
      class: state.currentId === item.id ? "project active" : "project",
      type: "button",
      onclick: async () => {
        state.currentId = item.id;
        state.panel = "flow";
        state.preview = null;
        state.error = "";
        state.message = "";
        await loadDetail();
        render();
      },
    }, [item.name, el("div", { class: "muted" }, [step?.label || ""])]));
  });
}

function renderSettingsPanel(main) {
  const form = state.settings || {};
  const baseUrl = el("input", { type: "text", value: form.base_url || "" });
  const model = el("input", { type: "text", value: form.model || "" });
  const apiKey = el("input", { type: "password", placeholder: form.has_key ? "已保存，留空则不改" : "密钥" });
  const timeout = el("input", { type: "number", value: form.timeout_seconds || 120 });
  const temperature = el("input", { type: "number", step: "0.1", value: form.temperature ?? 0.2 });
  main.append(el("div", { class: "card col" }, [
    el("strong", {}, ["模型"]),
    el("p", { class: "muted" }, ["密钥只存在本程序的 data 里，不会放进某一份标书。"]),
    field("接口地址", baseUrl),
    field("模型名", model),
    field("密钥", apiKey),
    field("超时（秒）", timeout),
    field("温度", temperature),
    el("div", { class: "row" }, [
      el("button", {
        class: "btn primary",
        type: "button",
        onclick: () => saveModel(baseUrl, model, apiKey, timeout, temperature),
      }, ["保存"]),
      el("button", { class: "btn", type: "button", onclick: testModel }, ["测试"]),
    ]),
  ]));
  const image = state.imageSettings || {};
  const imageUrl = el("input", { type: "text", value: image.base_url || "" });
  const imageModel = el("input", { type: "text", value: image.model || "" });
  const imageKey = el("input", { type: "password", placeholder: image.has_key ? "已保存，留空则不改" : "密钥" });
  main.append(el("div", { class: "card col" }, [
    el("strong", {}, ["生图模型"]),
    el("p", { class: "muted" }, [state.meta?.figure?.image_note || ""]),
    image.size ? el("p", { class: "muted" }, [`图片尺寸：${image.size}`]) : null,
    field("接口地址", imageUrl),
    field("模型名", imageModel),
    field("密钥", imageKey),
    el("div", { class: "row" }, [
      el("button", {
        class: "btn primary",
        type: "button",
        onclick: () => saveImage(imageUrl, imageModel, imageKey),
      }, ["保存"]),
      el("button", { class: "btn", type: "button", onclick: testImage }, ["测试"]),
    ]),
  ].filter(Boolean)));
}

async function saveModel(baseUrl, model, apiKey, timeout, temperature) {
  state.error = "";
  try {
    state.settings = await api("/api/settings/model", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: baseUrl.value,
        model: model.value,
        api_key: apiKey.value,
        timeout_seconds: Number(timeout.value),
        temperature: Number(temperature.value),
      }),
    });
    state.message = "模型已保存";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function testModel() {
  state.error = "";
  state.message = "正在测试模型…";
  render();
  try {
    const data = await api("/api/settings/model/test", { method: "POST" });
    state.message = data.reply ? `模型可用：${data.reply}` : "模型可用";
  } catch (err) {
    state.message = "";
    state.error = err.message;
  }
  render();
}

async function saveImage(baseUrl, model, apiKey) {
  state.error = "";
  try {
    state.imageSettings = await api("/api/settings/image", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        base_url: baseUrl.value,
        model: model.value,
        api_key: apiKey.value,
      }),
    });
    state.message = "生图模型已保存";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function testImage() {
  state.error = "";
  state.message = "正在测试生图…";
  render();
  try {
    await api("/api/settings/image/test", { method: "POST" });
    state.message = "生图模型可用";
  } catch (err) {
    state.message = "";
    state.error = err.message;
  }
  render();
}

function renderBidder(main) {
  const library = state.credential;
  if (!library) {
    main.append(el("p", { class: "muted" }, ["正在读取资信库。"]));
    return;
  }
  const sections = library.sections || [];
  const current = sections.find((item) => item.id === state.credentialTab) || sections[0];
  if (current && state.credentialTab !== current.id) state.credentialTab = current.id;
  main.append(el("div", { class: "card" }, [
    el("strong", {}, ["资信库"]),
    el("p", { class: "muted" }, ["这是你自己的公司资料，多个标书共用，不写进项目文件夹。"]),
  ]));
  main.append(el("div", { class: "steps" }, sections.map((item) => el("button", {
    class: item.id === current?.id ? "step active" : "step",
    type: "button",
    onclick: () => {
      state.credentialTab = item.id;
      state.recordForm = null;
      render();
    },
  }, [item.label]))));
  if (!current) return;
  if (current.kind === "records") renderCredentialRecords(main, current);
  else if (current.kind === "watermark") renderCredentialWatermark(main, current);
  else renderCredentialFields(main, current);
}

function credentialInput(item, value) {
  if (item.multiline) return el("textarea", { rows: "4" }, []);
  return el("input", { type: "text", value: value || "" });
}

function renderCredentialFields(main, section) {
  const values = state.credential?.values || {};
  const inputs = {};
  const fields = (section.fields || []).map((item) => {
    const input = credentialInput(item, values[item.id]);
    if (item.multiline) input.value = values[item.id] || "";
    inputs[item.id] = input;
    return field(item.label, input);
  });
  main.append(el("div", { class: "card col" }, [
    ...fields,
    el("button", {
      class: "btn primary",
      type: "button",
      onclick: () => saveCredentialFields(section.id, inputs),
    }, ["保存"]),
  ]));
}

async function saveCredentialFields(sectionId, inputs) {
  const payload = {};
  Object.entries(inputs).forEach(([key, input]) => {
    payload[key] = input.value;
  });
  try {
    state.credential = await api(`/api/credential/sections/${sectionId}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values: payload }),
    });
    state.bidder = await api("/api/bidder");
    state.message = "已保存";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function renderCredentialWatermark(main, section) {
  const watermark = state.credential?.watermark || {};
  const input = el("input", { type: "text", value: watermark.content || "" });
  const box = el("input", { type: "checkbox", checked: watermark.enabled ? "checked" : false });
  main.append(el("div", { class: "card col" }, [
    section.hint ? el("p", { class: "muted" }, [section.hint]) : null,
    el("label", { class: "line" }, [box, el("span", {}, ["启用水印"])]),
    field("水印文字", input),
    el("button", {
      class: "btn primary",
      type: "button",
      onclick: async () => {
        try {
          state.credential = await api("/api/credential/watermark", {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ enabled: box.checked, content: input.value }),
          });
          state.message = "水印设置已保存";
          state.error = "";
        } catch (err) {
          state.error = err.message;
        }
        render();
      },
    }, ["保存"]),
  ].filter(Boolean)));
}

function renderCredentialRecords(main, section) {
  const rows = state.credential?.records?.[section.id] || [];
  const form = state.recordForm && state.recordForm.section === section.id ? state.recordForm : null;
  main.append(el("div", { class: "card row" }, [
    el("button", {
      class: "btn",
      type: "button",
      onclick: () => {
        const values = {};
        (section.fields || []).forEach((item) => { values[item.id] = ""; });
        state.recordForm = { section: section.id, id: "", values };
        render();
      },
    }, ["新增"]),
  ]));
  if (form) main.append(recordEditor(section, form));
  if (!rows.length) main.append(el("p", { class: "muted" }, ["还没有记录。"]));
  rows.forEach((record) => {
    const title = record.values?.name || "未命名";
    main.append(el("div", { class: "card" }, [
      el("strong", {}, [title]),
      el("div", { class: "row" }, [
        el("button", {
          class: "btn",
          type: "button",
          onclick: () => {
            state.recordForm = { section: section.id, id: record.id, values: { ...record.values } };
            render();
          },
        }, ["编辑"]),
        el("button", { class: "btn", type: "button", onclick: () => deleteCredentialRecord(section.id, record.id) }, ["删除"]),
      ]),
      ...(record.images || []).map((image) => el("div", { class: "row" }, [
        el("img", { src: `/api/credential/images/${image.id}`, alt: image.name || "图片", class: "thumb" }),
        el("span", {}, [image.name || "图片"]),
        el("button", { class: "btn", type: "button", onclick: () => deleteCredentialImage(image.id) }, ["移除图片"]),
      ])),
    ]));
  });
}

function recordEditor(section, form) {
  const inputs = {};
  const fields = (section.fields || []).map((item) => {
    const input = credentialInput(item, form.values?.[item.id]);
    if (item.multiline) input.value = form.values?.[item.id] || "";
    inputs[item.id] = input;
    return field(item.label, input);
  });
  const file = el("input", { type: "file", accept: (state.credential?.image_suffixes || []).join(",") });
  return el("div", { class: "card col" }, [
    el("strong", {}, [form.id ? "编辑" : "新增"]),
    ...fields,
    section.images && form.id ? el("div", { class: "row" }, [
      file,
      el("button", { class: "btn", type: "button", onclick: () => uploadCredentialImage(section.id, form.id, file) }, ["上传图片"]),
    ]) : null,
    section.images && !form.id ? el("p", { class: "muted" }, ["先保存，再上传图片。"]) : null,
    el("div", { class: "row" }, [
      el("button", { class: "btn primary", type: "button", onclick: () => saveCredentialRecord(section, form, inputs) }, ["保存"]),
      el("button", { class: "btn", type: "button", onclick: () => { state.recordForm = null; render(); } }, ["取消"]),
    ]),
  ].filter(Boolean));
}

async function saveCredentialRecord(section, form, inputs) {
  const payload = {};
  Object.entries(inputs).forEach(([key, input]) => { payload[key] = input.value; });
  const path = form.id
    ? `/api/credential/${section.id}/records/${form.id}`
    : `/api/credential/${section.id}/records`;
  try {
    state.credential = await api(path, {
      method: form.id ? "PUT" : "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ values: payload }),
    });
    state.recordForm = null;
    state.message = "已保存";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function deleteCredentialRecord(sectionId, recordId) {
  if (!window.confirm("确定删除这条资料？图片会一起删掉。")) return;
  try {
    state.credential = await api(`/api/credential/${sectionId}/records/${recordId}`, { method: "DELETE" });
    if (state.recordForm?.id === recordId) state.recordForm = null;
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function uploadCredentialImage(sectionId, recordId, input) {
  const file = input.files && input.files[0];
  if (!file) {
    state.error = "请先选择图片";
    render();
    return;
  }
  const form = new FormData();
  form.append("file", file);
  try {
    state.credential = await api(`/api/credential/${sectionId}/records/${recordId}/images`, { method: "POST", body: form });
    state.message = "图片已上传";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function deleteCredentialImage(imageId) {
  try {
    state.credential = await api(`/api/credential/images/${imageId}`, { method: "DELETE" });
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function renderDuplicate(main) {
  const current = state.duplicate;
  if (!current) {
    main.append(el("p", { class: "muted" }, ["正在读取查重。"]));
    return;
  }
  const roles = current.roles || [];
  roles.forEach((role) => {
    const input = el("input", { type: "file", accept: (state.meta?.suffixes || []).join(",") });
    const files = (current.files || []).filter((item) => item.role === role.id);
    main.append(el("div", { class: "card col" }, [
      el("strong", {}, [role.label]),
      el("p", { class: "muted" }, [role.hint || ""]),
      el("div", { class: "row" }, [
        input,
        el("button", {
          class: "btn",
          type: "button",
          onclick: () => uploadDuplicate(role.id, input),
        }, ["上传"]),
      ]),
      ...files.map((item) => el("div", { class: "row" }, [
        el("span", {}, [`${item.name}（${item.chars} 字）`]),
        el("button", {
          class: "btn",
          type: "button",
          onclick: () => removeDuplicate(item.id),
        }, ["移除"]),
      ])),
    ]));
  });
  const running = current.status === "running";
  main.append(el("div", { class: "card row" }, [
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: running,
      onclick: () => runDuplicate(),
    }, ["开始查重"]),
    el("button", {
      class: "btn",
      type: "button",
      disabled: running || current.status !== "done",
      onclick: () => downloadDuplicate(),
    }, ["导出表格"]),
    el("span", { class: current.status === "error" ? "err" : "muted" }, [duplicateStatusText(current)]),
  ]));
  (current.dimensions || []).forEach((dimension) => {
    const hits = (current.hits || []).filter((item) => item.dimension === dimension.id);
    const body = [el("strong", {}, [dimension.label])];
    if (current.status !== "done") body.push(el("p", { class: "muted" }, ["查完后在这里看结果。"]));
    else if (!hits.length) body.push(el("p", { class: "muted" }, ["这一项没有发现重复。"]));
    else hits.forEach((hit) => {
      body.push(el("pre", {}, [hit.text || ""]));
      body.push(el("p", { class: "muted" }, [(hit.files || []).join("、")]));
    });
    main.append(el("div", { class: "card" }, body));
  });
  if (running && !state.dupTimer) state.dupTimer = window.setTimeout(refreshDuplicate, 2000);
}

function duplicateStatusText(current) {
  if (current.status === "running") return "正在查重";
  if (current.message) return current.message;
  if (current.status === "done") return "查重完成";
  return "还没开始查重";
}

async function uploadDuplicate(role, input) {
  const file = input.files && input.files[0];
  if (!file) {
    state.error = "请先选择文件";
    render();
    return;
  }
  state.error = "";
  const form = new FormData();
  form.append("role", role);
  form.append("file", file);
  try {
    state.duplicate = await api("/api/duplicate/files", { method: "POST", body: form });
    state.message = "已上传";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function removeDuplicate(fileId) {
  state.error = "";
  try {
    state.duplicate = await api(`/api/duplicate/files/${fileId}`, { method: "DELETE" });
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function runDuplicate() {
  state.error = "";
  state.message = "开始查重";
  try {
    state.duplicate = await api("/api/duplicate/run", { method: "POST" });
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function refreshDuplicate() {
  state.dupTimer = 0;
  try {
    state.duplicate = await api("/api/duplicate");
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function downloadDuplicate() {
  state.error = "";
  try {
    const res = await fetch("/api/duplicate/export");
    if (!res.ok) {
      const body = await res.json();
      throw new Error(body.message || "导出失败");
    }
    const blob = await res.blob();
    const header = res.headers.get("Content-Disposition") || "";
    const matched = /filename\*=UTF-8''([^;]+)/.exec(header);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = matched ? decodeURIComponent(matched[1]) : "查重结果.csv";
    link.click();
    URL.revokeObjectURL(url);
    state.message = "已开始下载表格";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function renderReject(main) {
  const current = state.reject;
  if (!current) {
    main.append(el("p", { class: "muted" }, ["正在读取废标项检查。"]));
    return;
  }
  const steps = current.steps || [];
  const step = steps.find((item) => item.id === current.step) || steps[0];
  main.append(el("div", { class: "steps" }, steps.map((item) => el("button", {
    class: item.id === step?.id ? "step active" : "step",
    type: "button",
    onclick: () => moveReject(item.id),
  }, [item.label]))));
  if (step?.view === "items") renderRejectItems(main, current);
  else if (step?.view === "result") renderRejectResult(main, current);
  else renderRejectFiles(main, current);
  if (current.status === "running" && !state.rejectTimer) {
    state.rejectTimer = window.setTimeout(refreshReject, 2000);
  }
}

function renderRejectFiles(main, current) {
  (current.roles || []).forEach((role) => {
    const input = el("input", { type: "file", accept: (state.meta?.suffixes || []).join(",") });
    const files = (current.files || []).filter((item) => item.role === role.id);
    main.append(el("div", { class: "card col" }, [
      el("strong", {}, [role.label]),
      el("p", { class: "muted" }, [role.hint || ""]),
      el("div", { class: "row" }, [
        input,
        el("button", { class: "btn", type: "button", onclick: () => uploadReject(role.id, input) }, ["上传"]),
      ]),
      ...files.map((item) => el("div", { class: "row" }, [
        el("span", {}, [`${item.name}（${item.chars} 字）`]),
        el("button", { class: "btn", type: "button", onclick: () => removeReject(item.id) }, ["移除"]),
      ])),
    ]));
  });
  const tenderCount = (current.files || []).filter((item) => item.role === current.tender_role && item.chars > 0).length;
  const bidCount = (current.files || []).filter((item) => item.role === current.bid_role).length;
  const ready = tenderCount >= current.min_tender_files && bidCount >= current.min_bid_files;
  main.append(el("div", { class: "footer" }, [
    el("span", { class: "muted" }, [ready ? "" : "先上传招标文件和投标文件"]),
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: !ready || current.status === "running",
      onclick: () => moveReject(rejectStepByView(current, "items")),
    }, ["下一步"]),
  ]));
}

function renderRejectItems(main, current) {
  main.append(el("div", { class: "card row" }, [
    el("button", {
      class: "btn",
      type: "button",
      disabled: current.status === "running",
      onclick: () => runRejectExtract(),
    }, ["重新提取"]),
    el("button", {
      class: "btn",
      type: "button",
      disabled: current.status === "running",
      onclick: () => {
        current.items = current.items || [];
        current.items.push({ id: "", text: "", source: "custom", enabled: true });
        render();
      },
    }, ["加一条"]),
    el("span", { class: current.status === "error" ? "err" : "muted" }, [rejectStatusText(current)]),
  ]));
  if (!(current.items || []).length) {
    main.append(el("p", { class: "muted" }, ["还没有检查项。"]));
  }
  (current.items || []).forEach((item) => {
    main.append(el("div", { class: "card row" }, [
      el("input", { type: "checkbox", checked: item.enabled ? "checked" : false, onchange: (event) => { item.enabled = event.target.checked; } }),
      el("input", { value: item.text || "", oninput: (event) => { item.text = event.target.value; if (!item.source) item.source = "custom"; } }),
      el("span", { class: "muted" }, [item.source === "custom" ? "自定义" : "抽出"]),
      el("button", {
        class: "btn",
        type: "button",
        onclick: () => {
          current.items = current.items.filter((row) => row !== item);
          render();
        },
      }, ["删除"]),
    ]));
  });
  main.append(el("div", { class: "footer" }, [
    el("button", { class: "btn", type: "button", onclick: () => moveReject(rejectStepByView(current, "files")) }, ["上一步"]),
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: current.status === "running",
      onclick: () => moveReject(rejectStepByView(current, "result")),
    }, ["下一步"]),
  ]));
}

function renderRejectResult(main, current) {
  const running = current.status === "running";
  const bids = (current.files || []).filter((item) => item.role === current.bid_role);
  main.append(el("div", { class: "card row" }, [
    ...(current.checks || []).map((item) => el("label", { class: "line" }, [
      el("input", {
        type: "checkbox",
        checked: item.enabled ? "checked" : false,
        onchange: (event) => { item.enabled = event.target.checked; },
      }),
      el("span", {}, [item.label]),
    ])),
    el("button", { class: "btn primary", type: "button", disabled: running, onclick: () => runReject() }, ["开始检查"]),
    el("button", {
      class: "btn",
      type: "button",
      disabled: running || current.status !== "done",
      onclick: () => downloadReject(),
    }, ["导出表格"]),
    el("span", { class: current.status === "error" ? "err" : "muted" }, [rejectStatusText(current)]),
  ]));
  main.append(el("label", { class: "col" }, [
    el("span", { class: "muted" }, ["按投标文件看"]),
    el("select", {
      onchange: (event) => { state.rejectFile = event.target.value; render(); },
    }, [
      el("option", { value: "", selected: !state.rejectFile }, ["全部"]),
      ...bids.map((item) => el("option", { value: item.id, selected: state.rejectFile === item.id }, [item.name])),
    ]),
  ]));
  const findings = (current.findings || []).filter((item) => !state.rejectFile || item.file_id === state.rejectFile);
  if (current.status === "done" && !findings.length) {
    main.append(el("p", { class: "muted" }, ["这次没有查出问题。"]));
  }
  findings.forEach((item) => {
    const check = (current.checks || []).find((row) => row.id === item.check);
    main.append(el("div", { class: "card" }, [
      el("strong", {}, [item.title || "问题"]),
      el("p", { class: "muted" }, [[check?.label, item.file_name].filter(Boolean).join(" · ")]),
      item.evidence ? el("pre", {}, [item.evidence]) : null,
      item.reason ? el("p", {}, [item.reason]) : null,
      item.suggestion ? el("p", { class: "muted" }, [item.suggestion]) : null,
      el("button", { class: "btn", type: "button", onclick: () => deleteFinding(item.id) }, ["不是问题"]),
    ].filter(Boolean)));
  });
  main.append(el("div", { class: "footer" }, [
    el("button", { class: "btn", type: "button", onclick: () => moveReject(rejectStepByView(current, "items")) }, ["上一步"]),
  ]));
}

function rejectStepByView(current, view) {
  return (current.steps || []).find((item) => item.view === view)?.id || "";
}

function rejectView(current) {
  return (current.steps || []).find((item) => item.id === current.step)?.view || "";
}

function rejectStatusText(current) {
  if (current.status === "running") return rejectView(current) === "items" ? "正在提取检查项" : "正在检查";
  return current.message || "";
}

async function refreshReject() {
  state.rejectTimer = 0;
  try {
    state.reject = await api("/api/reject");
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function uploadReject(role, input) {
  const file = input.files && input.files[0];
  if (!file) {
    state.error = "请先选择文件";
    render();
    return;
  }
  const form = new FormData();
  form.append("role", role);
  form.append("file", file);
  try {
    state.reject = await api("/api/reject/files", { method: "POST", body: form });
    state.error = "";
    state.message = "已上传";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function removeReject(fileId) {
  try {
    state.reject = await api(`/api/reject/files/${fileId}`, { method: "DELETE" });
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function moveReject(stepId) {
  const current = state.reject;
  if (!current) return;
  state.error = "";
  try {
    const targetView = (current.steps || []).find((item) => item.id === stepId)?.view;
    if (targetView === "items" && rejectView(current) === "files" && !(current.items || []).length) {
      state.reject = await api("/api/reject/extract", { method: "POST" });
      state.message = "正在提取检查项";
      render();
      return;
    }
    if (rejectView(current) === "items" && targetView !== "items") {
      state.reject = await api("/api/reject/items", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: current.items || [] }),
      });
    }
    state.reject = await api("/api/reject/step", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ step: stepId }),
    });
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function runRejectExtract() {
  try {
    if (state.reject) {
      state.reject = await api("/api/reject/items", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: state.reject.items || [] }),
      });
    }
    state.reject = await api("/api/reject/extract", { method: "POST" });
    state.error = "";
    state.message = "正在提取检查项";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function runReject() {
  try {
    state.reject = await api("/api/reject/checks", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ checks: state.reject?.checks || [] }),
    });
    state.reject = await api("/api/reject/run", { method: "POST" });
    state.error = "";
    state.message = "正在检查";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function deleteFinding(findingId) {
  if (!window.confirm("确定这条不是问题？删掉后导出里也不会有。")) return;
  try {
    state.reject = await api(`/api/reject/findings/${findingId}`, { method: "DELETE" });
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function downloadReject() {
  state.error = "";
  try {
    const res = await fetch("/api/reject/export");
    if (!res.ok) {
      const body = await res.json();
      throw new Error(body.message || "导出失败");
    }
    const blob = await res.blob();
    const header = res.headers.get("Content-Disposition") || "";
    const matched = /filename\*=UTF-8''([^;]+)/.exec(header);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = matched ? decodeURIComponent(matched[1]) : "废标项检查.csv";
    link.click();
    URL.revokeObjectURL(url);
    state.message = "已开始下载表格";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function renderFiles(main, current) {
  const fileInput = el("input", {
    type: "file",
    multiple: true,
    accept: (state.meta?.suffixes || []).join(","),
  });
  const fileButtons = (current.files || []).map((file) => el("button", {
    class: state.preview?.id === file.id ? "btn file-btn active" : "btn file-btn",
    type: "button",
    onclick: async () => {
      try {
        await loadPreview(file.id);
        state.error = "";
      } catch (err) {
        state.error = err.message;
      }
      render();
    },
  }, [`${file.name}（${file.chars} 字）`]));
  const removeId = state.preview?.id;
  main.append(el("div", { class: "card col" }, [
    el("p", { class: "muted" }, ["上传招标文件。右边是抽出的正文，确认能看清再下一步。"]),
    el("div", { class: "row" }, [
      fileInput,
      el("button", { class: "btn", type: "button", onclick: () => uploadFiles(current.id, fileInput) }, ["上传"]),
      removeId ? el("button", { class: "btn", type: "button", onclick: () => removeFile(current.id, removeId) }, ["移除当前文件"]) : el("span"),
    ]),
  ]));
  main.append(el("div", { class: "split" }, [
    el("div", { class: "col" }, fileButtons.length ? fileButtons : [el("p", { class: "muted" }, ["还没有文件"])]),
    el("pre", { class: "preview" }, [state.preview?.text || "上传后在这里看正文。"]),
  ]));
}

function renderFlowSettings(main, current) {
  const mode = el("select", { "data-field": "mode" });
  (state.meta?.modes || []).forEach((item) => {
    const option = el("option", { value: item.id }, [item.label]);
    if (item.id === current.mode) option.selected = true;
    mode.append(option);
  });
  const missing = el("select", { "data-field": "missing" });
  (state.meta?.writing?.missing_modes || []).forEach((item) => {
    const option = el("option", { value: item.id }, [item.label]);
    if (item.id === current.missing_mode) option.selected = true;
    missing.append(option);
  });
  const missingText = el("p", { class: "muted" }, [
    (state.meta?.writing?.missing_modes || []).find((item) => item.id === (missing.value || current.missing_mode))?.description || "",
  ]);
  missing.addEventListener("change", () => {
    const found = (state.meta?.writing?.missing_modes || []).find((item) => item.id === missing.value);
    missingText.textContent = found?.description || "";
  });
  const wordMin = el("input", { type: "number", value: current.word_min || 0, "data-field": "min" });
  const wordMax = el("input", { type: "number", value: current.word_max || 0, "data-field": "max" });
  const sectionWords = el("input", { type: "number", value: current.section_words || 0, "data-field": "section-words" });
  const repair = el("input", { type: "checkbox", "data-field": "repair" });
  repair.checked = !!current.word_repair;
  const anonymous = el("input", { type: "checkbox", "data-field": "anonymous" });
  anonymous.checked = !!current.anonymous;
  const source = el("select", { "data-field": "source" });
  (state.meta?.writing?.source_modes || []).forEach((item) => {
    const option = el("option", { value: item.id }, [item.label]);
    if (item.id === current.source_mode) option.selected = true;
    source.append(option);
  });
  const sourceInput = el("input", { type: "file", accept: (state.meta?.suffixes || []).join(",") });
  const locked = !!current.settings_locked;
  const figureMode = el("select", { "data-field": "figure-mode" });
  (state.meta?.figure?.modes || []).forEach((item) => {
    const option = el("option", { value: item.id }, [item.label]);
    if (item.id === current.figure_mode) option.selected = true;
    figureMode.append(option);
  });
  const figureLayout = el("select", { "data-field": "figure-layout" });
  (state.meta?.figure?.layouts || []).forEach((item) => {
    const option = el("option", { value: item.id }, [item.label]);
    if (item.id === current.figure_layout) option.selected = true;
    figureLayout.append(option);
  });
  const ratio = el("input", { type: "number", value: current.figure_ratio || 0, "data-field": "ratio" });
  const template = el("select", { "data-field": "template" });
  (state.meta?.templates?.items || []).forEach((item) => {
    const option = el("option", { value: item.id }, [item.preset ? item.label : `${item.label}（我的）`]);
    if (item.id === current.template_id) option.selected = true;
    template.append(option);
  });
  const pickedIds = new Set(current.knowledge_ids || []);
  const knowledgeBox = el("div", { class: "scroll col" }, (state.library?.docs || []).map((doc) => {
    const box = el("input", { type: "checkbox", value: doc.id, "data-field": "knowledge" });
    box.checked = pickedIds.has(doc.id);
    box.disabled = !!current.settings_locked;
    const folder = (state.library?.folders || []).find((item) => item.id === doc.folder_id);
    const name = folder ? `${folder.name} / ${doc.name}` : doc.name;
    return el("label", { class: "line" }, [box, `${name}（${doc.chars} 字）`]);
  }));
  [mode, missing, wordMin, wordMax, sectionWords, repair, anonymous, source, figureMode, figureLayout, ratio].forEach((node) => {
    node.disabled = locked;
  });
  main.append(el("div", { class: "card col" }, [
    el("p", { class: "muted" }, [state.meta?.writing?.later_note || ""]),
    locked ? el("p", { class: "muted" }, [state.meta?.writing?.settings_lock_note || ""]) : null,
    field("写法", mode),
    field("缺资料时怎么写", missing),
    missingText,
    field("全文最少字数，0 表示先不限制", wordMin),
    field("全文最多字数，0 表示先不限制", wordMax),
    field(state.meta?.writing?.section_words_note || "每小节大约多少字，0 表示先不限制", sectionWords),
    el("label", { class: "line" }, [repair, state.meta?.writing?.repair_note || "字数不够时再补写一次"]),
    el("label", { class: "line" }, [anonymous, "暗标：技术标不写公司名（写正文时再用）"]),
    field("旧方案怎么用", source),
    el("p", { class: "muted" }, [state.meta?.writing?.source_note || ""]),
    locked ? el("p", { class: "muted" }, ["正文已经开始写，不能再更换旧方案。"]) : el("div", { class: "row" }, [
      sourceInput,
      el("button", {
        class: "btn",
        type: "button",
        onclick: () => uploadSource(current.id, sourceInput),
      }, ["上传旧方案"]),
    ]),
    current.source ? el("div", { class: "row" }, [
      el("span", {}, [`${current.source.name}（${current.source.chars} 字）`]),
      el("button", {
        class: "btn",
        type: "button",
        disabled: locked,
        onclick: () => removeSource(current.id),
      }, ["移除"]),
    ]) : null,
    el("strong", {}, ["参考知识库"]),
    el("p", { class: "muted" }, [state.library?.note || ""]),
    (state.library?.docs || []).length ? knowledgeBox : el("p", { class: "muted" }, ["知识库里还没有文档。"]),
    field("配图方式", figureMode),
    field("配图位置", figureLayout),
    field("配图比例，0 到 100", ratio),
    el("p", { class: "muted" }, [state.meta?.figure?.note || ""]),
    el("p", { class: "muted" }, [state.meta?.figure?.ratio_note || ""]),
    field("导出版式", template),
    el("p", { class: "muted" }, [state.meta?.templates?.note || ""]),
    el("button", {
      class: "btn primary",
      type: "button",
      onclick: () => saveFlowSettings(current, false),
    }, ["保存"]),
  ].filter(Boolean)));
  main._flowSettings = { mode, missing, wordMin, wordMax, anonymous, source };
}

async function uploadSource(projectId, input) {
  const file = input.files && input.files[0];
  if (!file) {
    state.error = "请先选择旧方案";
    render();
    return;
  }
  const form = new FormData();
  form.append("file", file);
  try {
    state.detail.project = await api(`/api/projects/${projectId}/source`, { method: "POST", body: form });
    state.message = "旧方案已上传。已有目录和正文先留着。";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function removeSource(projectId) {
  try {
    state.detail.project = await api(`/api/projects/${projectId}/source`, { method: "DELETE" });
    state.message = "已移除旧方案。已有目录和正文先留着。";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function saveFlowSettings(current, quiet) {
  const box = document.querySelector("[data-settings='1']");
  if (!box) return;
  const payload = {
    mode: box.querySelector("[data-field='mode']").value,
    missing_mode: box.querySelector("[data-field='missing']").value,
    word_min: Number(box.querySelector("[data-field='min']").value || 0),
    word_max: Number(box.querySelector("[data-field='max']").value || 0),
    section_words: Number(box.querySelector("[data-field='section-words']").value || 0),
    word_repair: box.querySelector("[data-field='repair']").checked,
    anonymous: box.querySelector("[data-field='anonymous']").checked,
    source_mode: box.querySelector("[data-field='source']").value,
    knowledge_ids: [...box.querySelectorAll("[data-field='knowledge']")].filter((item) => item.checked).map((item) => item.value),
    figure_mode: box.querySelector("[data-field='figure-mode']").value,
    figure_layout: box.querySelector("[data-field='figure-layout']").value,
    figure_ratio: Number(box.querySelector("[data-field='ratio']").value || 0),
    template_id: box.querySelector("[data-field='template']").value,
  };
  await saveProject(payload);
  if (!quiet) {
    state.message = "生成设置已保存";
    state.error = "";
    await loadBase();
    render();
  }
}

function orderedResults(current) {
  const mode = modeOf(current.mode);
  const order = [...(mode?.items || []), ...(mode?.optional || [])];
  const results = state.detail?.results || [];
  return order
    .map((id) => results.find((item) => item.id === id))
    .filter(Boolean);
}

function renderParse(main, current) {
  const parseState = current.parse || {};
  const running = parseState.status === "running";
  const currentLabel = itemOf(parseState.current)?.label || "";
  main.append(el("div", { class: "card col" }, [
    el("p", { class: "muted" }, ["按当前写法自动解析，不用勾选。结果出来后再下一步。"]),
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: running,
      onclick: () => runParse(current.id),
    }, [running ? "正在解析…" : "开始解析"]),
    running && currentLabel ? el("p", { class: "muted" }, [`正在处理：${currentLabel}`]) : el("span"),
    parseState.message ? el("p", { class: "err" }, [parseState.message]) : el("span"),
  ]));
  if ((current.sections || []).length) {
    const section = el("select");
    section.append(el("option", { value: "" }, ["还没确定标段"]));
    current.sections.forEach((name) => {
      const option = el("option", { value: name }, [name]);
      if (name === current.section_name) option.selected = true;
      section.append(option);
    });
    main.append(el("div", { class: "card" }, [
      field("这份标书写哪个标段", section),
      el("button", {
        class: "btn",
        type: "button",
        onclick: async () => {
          try {
            await saveProject({ section_name: section.value });
            state.message = "标段已保存";
            state.error = "";
          } catch (err) {
            state.error = err.message;
          }
          render();
        },
      }, ["保存标段"]),
    ]));
  }
  orderedResults(current).forEach((result) => {
    const failed = result.status === "error";
    main.append(el("div", { class: "card col" }, [
      el("strong", {}, [result.label || itemOf(result.id)?.label || result.id]),
      failed ? el("p", { class: "err" }, [result.error || "这项没解析成"]) : el("pre", {}, [result.content || ""]),
      failed ? el("button", {
        class: "btn",
        type: "button",
        disabled: running,
        onclick: () => runParse(current.id, result.id),
      }, [state.meta?.phrases?.parse_retry || "再解析这项"]) : null,
    ].filter(Boolean)));
  });
}

function isRunning() {
  const current = project();
  if (!current) return false;
  return [current.parse?.status, current.outline_job?.status, current.facts_job?.status, current.draft_job?.status]
    .includes("running");
}

function syncEditors() {
  const current = project();
  if (!current) return;
  const outlineBusy = current.outline_job?.status === "running";
  const factsBusy = current.facts_job?.status === "running";
  if (state.boundId !== current.id) {
    state.boundId = current.id;
    state.tree = JSON.parse(JSON.stringify(state.detail.outline || []));
    state.factItems = JSON.parse(JSON.stringify(state.detail.facts || []));
    state.picked = "";
  } else {
    if (state.wasOutline && !outlineBusy) {
      state.tree = JSON.parse(JSON.stringify(state.detail.outline || []));
    }
    if (state.wasFacts && !factsBusy) {
      state.factItems = JSON.parse(JSON.stringify(state.detail.facts || []));
    }
  }
  state.wasOutline = outlineBusy;
  state.wasFacts = factsBusy;
}

function blankNode() {
  return {
    id: Math.random().toString(16).slice(2, 10),
    title: "新的一节",
    attr: state.meta?.outline_attrs?.[0]?.id || "",
    content_mode: state.meta?.content_modes?.[0]?.id || "",
    children: [],
  };
}

function findPlace(nodes, id) {
  for (let index = 0; index < nodes.length; index += 1) {
    if (nodes[index].id === id) return { list: nodes, index };
    const nested = findPlace(nodes[index].children || [], id);
    if (nested) return nested;
  }
  return null;
}

function parentOf(nodes, id, parent) {
  for (const node of nodes) {
    if (node.id === id) return parent;
    const nested = parentOf(node.children || [], id, node);
    if (nested) return nested;
  }
  return null;
}

function moveNode(id, delta) {
  const place = findPlace(state.tree, id);
  if (!place) return;
  const next = place.index + delta;
  if (next < 0 || next >= place.list.length) return;
  const [item] = place.list.splice(place.index, 1);
  place.list.splice(next, 0, item);
  render();
}

function indentNode(id) {
  const place = findPlace(state.tree, id);
  if (!place || place.index === 0) return;
  const previous = place.list[place.index - 1];
  previous.children = previous.children || [];
  const [item] = place.list.splice(place.index, 1);
  previous.children.push(item);
  render();
}

function outdentNode(id) {
  const parent = parentOf(state.tree, id, null);
  if (!parent) return;
  const place = findPlace(state.tree, id);
  const upper = findPlace(state.tree, parent.id);
  if (!place || !upper) return;
  const [item] = place.list.splice(place.index, 1);
  upper.list.splice(upper.index + 1, 0, item);
  render();
}

function renderNode(node, depth) {
  const attrs = state.meta?.outline_attrs || [];
  const modes = state.meta?.content_modes || [];
  return el("div", {}, [
    el("div", { class: "tree-row", style: `margin-left:${depth * 18}px` }, [
      el("input", {
        value: node.title || "",
        oninput: (event) => { node.title = event.target.value; },
      }),
      el("select", {
        onchange: (event) => { node.attr = event.target.value; },
      }, attrs.map((item) => el("option", { value: item.id, selected: item.id === node.attr }, [item.label]))),
      el("select", {
        onchange: (event) => { node.content_mode = event.target.value; },
      }, modes.map((item) => el("option", { value: item.id, selected: item.id === node.content_mode }, [item.label]))),
      el("button", { class: "btn", type: "button", onclick: () => moveNode(node.id, -1) }, ["上移"]),
      el("button", { class: "btn", type: "button", onclick: () => moveNode(node.id, 1) }, ["下移"]),
      el("button", { class: "btn", type: "button", onclick: () => indentNode(node.id) }, ["降一级"]),
      el("button", { class: "btn", type: "button", onclick: () => outdentNode(node.id) }, ["升一级"]),
      el("button", { class: "btn", type: "button", onclick: () => {
        node.children = node.children || [];
        node.children.push(blankNode());
        render();
      } }, ["加子节"]),
      el("button", { class: "btn", type: "button", onclick: () => {
        const place = findPlace(state.tree, node.id);
        if (place) place.list.splice(place.index, 1);
        render();
      } }, ["删除"]),
    ]),
    ...(node.children || []).map((child) => renderNode(child, depth + 1)),
  ]);
}

function renderOutline(main, current) {
  const job = current.outline_job || {};
  main.append(el("div", { class: "card row" }, [
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: job.status === "running",
      onclick: () => runAction(() => api(`/api/projects/${current.id}/outline`, { method: "POST" }), "正在生成目录"),
    }, ["生成目录"]),
    el("button", {
      class: "btn",
      type: "button",
      onclick: () => {
        state.tree.push(blankNode());
        render();
      },
    }, ["加一节"]),
    el("button", {
      class: "btn",
      type: "button",
      onclick: () => runAction(async () => {
        await api(`/api/projects/${current.id}/outline`, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ nodes: state.tree }),
        });
        state.message = "目录已保存";
      }),
    }, ["保存目录"]),
    job.message ? el("span", { class: job.status === "error" ? "err" : "muted" }, [job.current ? `${job.current} ${job.message}` : job.message]) : null,
  ].filter(Boolean)));
  if (!state.tree.length) {
    main.append(el("p", { class: "muted" }, ["还没有目录。可以生成，也可以自己加一节。"]));
    return;
  }
  main.append(el("div", { class: "card" }, state.tree.map((node) => renderNode(node, 0))));
}

function renderFacts(main, current) {
  const job = current.facts_job || {};
  main.append(el("div", { class: "card row" }, [
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: job.status === "running",
      onclick: () => runAction(() => api(`/api/projects/${current.id}/facts`, { method: "POST" }), "正在整理全局事实"),
    }, ["生成全局事实"]),
    el("button", { class: "btn", type: "button", onclick: () => saveFacts(current, false) }, ["保存"]),
    job.message ? el("span", { class: job.status === "error" ? "err" : "muted" }, [job.message]) : null,
  ].filter(Boolean)));
  if (!state.factItems.length) {
    main.append(el("p", { class: "muted" }, ["还没有全局事实。生成后可以改文字。"]));
    return;
  }
  state.factItems.forEach((item) => {
    main.append(el("label", { class: "col" }, [
      el("span", { class: "muted" }, [item.label || "事实"]),
      el("input", { value: item.value || "", oninput: (event) => { item.value = event.target.value; } }),
    ]));
  });
}

async function saveFacts(current, clearDrafts) {
  await runAction(async () => {
    await api(`/api/projects/${current.id}/facts`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ items: state.factItems, clear_drafts: clearDrafts }),
    });
    state.message = clearDrafts ? "已保存，并清空了旧正文" : "全局事实已保存";
    await loadDetail();
  });
}

function sectionCharsText(count) {
  // 和补写时一样，按正文字符数显示，方便对照每小节字数。
  const template = state.meta?.writing?.section_chars || "（{{count}} 字）";
  return template.replaceAll("{{count}}", String(count));
}

function draftLeaves() {
  const found = [];
  const walk = (nodes) => {
    nodes.forEach((node) => {
      const children = node.children || [];
      if (children.length) walk(children);
      else found.push(node);
    });
  };
  walk(state.tree || []);
  return found;
}

function renderDraft(main, current) {
  const job = current.draft_job || {};
  const drafts = state.detail?.drafts || [];
  const nodes = draftLeaves();
  if (!state.picked && nodes[0]) state.picked = nodes[0].id;
  const picked = nodes.find((node) => node.id === state.picked) || nodes[0];
  const draft = drafts.find((item) => item.id === picked?.id);
  main.append(el("div", { class: "card row" }, [
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: job.status === "running",
      onclick: () => runAction(() => api(`/api/projects/${current.id}/draft`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ replace: false }),
      }), "开始写正文"),
    }, [job.status === "paused" ? "继续写" : "开始写"]),
    el("button", {
      class: "btn",
      type: "button",
      disabled: job.status !== "running",
      onclick: () => runAction(() => api(`/api/projects/${current.id}/draft/pause`, { method: "POST" }), "这一节写完就停"),
    }, ["暂停"]),
    el("button", {
      class: "btn",
      type: "button",
      disabled: job.status === "running",
      onclick: () => {
        if (!window.confirm("重新写会清掉已有正文。确定吗？")) return;
        runAction(() => api(`/api/projects/${current.id}/draft`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ replace: true }),
        }), "正在重写");
      },
    }, ["全部重写"]),
    el("button", { class: "btn", type: "button", onclick: () => downloadWord(current) }, ["导出 Word"]),
    job.message ? el("span", { class: job.status === "error" ? "err" : "muted" }, [job.current ? `${job.current}：${job.message}` : job.message]) : null,
  ].filter(Boolean)));
  if (!nodes.length) {
    main.append(el("p", { class: "muted" }, ["先在目录里准备好章节。"]));
    return;
  }
  main.append(el("div", { class: "split" }, [
    el("div", { class: "card" }, nodes.map((node) => {
      const found = drafts.find((item) => item.id === node.id);
      const title = node.title || "未命名";
      return el("button", {
        class: node.id === picked?.id ? "btn file-btn active" : "btn file-btn",
        type: "button",
        style: "white-space:normal;text-align:left;width:100%;margin-bottom:6px",
        onclick: () => { state.picked = node.id; render(); },
      }, [
        title,
        found ? el("div", { class: "muted" }, [sectionCharsText(String(found.content || "").length)]) : null,
      ].filter(Boolean));
    })),
    el("div", { class: "card" }, [
      el("strong", {}, [picked?.title || ""]),
      el("pre", {}, [draft?.content || (draft?.error ? "" : "这一节还没写。")]),
      draft?.error ? el("p", { class: "err" }, [draft.error]) : null,
      draft?.short ? el("p", { class: "muted" }, [state.meta?.writing?.repair_short || "这一节偏短。"]) : null,
      draft?.figure?.error ? el("p", { class: "err" }, [draft.figure.error]) : null,
      draft?.figure?.file ? el("img", {
        class: "figure",
        src: `/api/projects/${current.id}/figures/${picked.id}`,
        alt: draft.figure.title || "配图",
      }) : null,
      draft?.figure?.title ? el("p", { class: "muted" }, [`图 ${draft.figure.title}`]) : null,
      el("textarea", {
        rows: "3",
        placeholder: "想怎么改，写在这里。留空就按原来的要求重写。",
        oninput: (event) => { state.rewriteNote = event.target.value; },
      }, [state.rewriteNote || ""]),
      el("button", {
        class: "btn",
        type: "button",
        disabled: !picked || job.status === "running",
        onclick: () => picked && runAction(() => api(`/api/projects/${current.id}/drafts/${picked.id}/rewrite`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ note: state.rewriteNote || "" }),
        }), "正在重写这一节"),
      }, ["重写这一节"]),
    ].filter(Boolean)),
  ]));
}

async function downloadWord(current) {
  state.error = "";
  try {
    const res = await fetch(`/api/projects/${current.id}/export`);
    if (!res.ok) {
      const body = await res.json();
      throw new Error(body.message || "导出失败");
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "标书.docx";
    link.click();
    URL.revokeObjectURL(url);
    state.message = "已开始下载 Word";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function runAction(task, pendingMessage) {
  state.error = "";
  state.message = pendingMessage || "";
  render();
  try {
    await task();
    await loadDetail();
  } catch (err) {
    if (String(err.message || "").includes("清空正文")) {
      const current = project();
      if (current && window.confirm("保存后会清空已经写好的正文。确定保存吗？")) {
        await saveFacts(current, true);
        return;
      }
    }
    state.error = err.message;
  }
  render();
}

function renderPending(main, step) {
  main.append(el("div", { class: "card" }, [
    el("p", { class: "muted" }, [step.pending || "这一步还没做。"]),
  ]));
}

function nextBlockReason(current, step) {
  if (!step?.ready) return "这一步还没做";
  if (step.view === "files" && !(current.files || []).some((file) => file.chars > 0)) {
    return "上传完能看清正文的招标文件，才能下一步";
  }
  if (step.view === "parse" && current.parse?.status === "running") return "解析还在进行";
  if (step.view === "parse" && current.parse?.status !== "done") return "解析完成后才能下一步";
  if (step.view === "outline" && current.outline_job?.status === "running") return "目录还在生成";
  if (step.view === "outline" && !state.tree.length) return "先生成或保存目录";
  if (step.view === "facts" && current.facts_job?.status === "running") return "全局事实还在整理";
  if (step.view === "facts" && !state.factItems.length) return "先生成全局事实";
  if (step.view === "draft" && current.draft_job?.status === "running") return "正文还在写";
  return "";
}

async function goStep(current, stepId) {
  state.error = "";
  state.message = "";
  const step = steps().find((item) => item.id === current.step) || steps()[0];
  if (step?.view === "settings" && document.querySelector("[data-settings='1']")) {
    const box = document.querySelector("[data-settings='1']");
    try {
      await saveFlowSettings(current, true);
    } catch (err) {
      state.error = err.message;
      render();
      return;
    }
  }
  if (step?.view === "outline" && state.tree.length) {
    try {
      await api(`/api/projects/${current.id}/outline`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ nodes: state.tree }),
      });
    } catch (err) {
      state.error = err.message;
      render();
      return;
    }
  }
  if (step?.view === "facts" && state.factItems.length) {
    try {
      await api(`/api/projects/${current.id}/facts`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ items: state.factItems, clear_drafts: false }),
      });
    } catch (err) {
      if (String(err.message || "").includes("清空正文")) {
        if (!window.confirm("保存后会清空已经写好的正文。确定保存吗？")) return;
        try {
          await api(`/api/projects/${current.id}/facts`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ items: state.factItems, clear_drafts: true }),
          });
        } catch (inner) {
          state.error = inner.message;
          render();
          return;
        }
      } else {
        state.error = err.message;
        render();
        return;
      }
    }
  }
  try {
    await saveProject({ step: stepId });
    await loadBase();
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function renderFlow(main) {
  const current = project();
  if (!current) {
    main.append(el("p", { class: "muted" }, ["先在左边新建一份标书。"]));
    return;
  }
  const currentStep = steps().find((item) => item.id === current.step) || steps()[0];
  const index = Math.max(0, stepIndex(currentStep?.id));
  main.append(el("div", { class: "steps" }, steps().map((item, itemIndex) => el("button", {
    class: item.id === currentStep?.id ? "step active" : itemIndex < index ? "step done" : "step",
    type: "button",
    onclick: () => goStep(current, item.id),
  }, [`${itemIndex + 1}. ${item.label}`]))));

  if (currentStep?.view === "files") renderFiles(main, current);
  else if (currentStep?.view === "settings") renderFlowSettings(main, current);
  else if (currentStep?.view === "parse") renderParse(main, current);
  else if (currentStep?.view === "outline") renderOutline(main, current);
  else if (currentStep?.view === "facts") renderFacts(main, current);
  else if (currentStep?.view === "draft") renderDraft(main, current);
  else renderPending(main, currentStep);

  const reason = nextBlockReason(current, currentStep);
  const prev = steps()[index - 1];
  const next = steps()[index + 1];
  main.append(el("div", { class: "footer" }, [
    el("button", {
      class: "btn",
      type: "button",
      disabled: !prev,
      onclick: () => prev && goStep(current, prev.id),
    }, ["上一步"]),
    el("span", { class: "muted" }, [reason]),
    el("button", {
      class: "btn primary",
      type: "button",
      disabled: !next || !!reason,
      onclick: () => next && !reason && goStep(current, next.id),
    }, ["下一步"]),
  ]));
}

async function uploadFiles(id, input) {
  const files = [...(input.files || [])];
  if (!files.length) {
    state.error = "请先选择文件";
    render();
    return;
  }
  state.error = "";
  try {
    let lastId = "";
    for (const file of files) {
      const form = new FormData();
      form.append("file", file);
      const saved = await api(`/api/projects/${id}/files`, { method: "POST", body: form });
      lastId = saved.id;
    }
    state.message = "文件已上传";
    await loadDetail();
    if (lastId) await loadPreview(lastId);
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function removeFile(projectId, fileId) {
  try {
    await api(`/api/projects/${projectId}/files/${fileId}`, { method: "DELETE" });
    if (state.preview?.id === fileId) state.preview = null;
    await loadDetail();
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function runParse(id, itemId) {
  state.error = "";
  state.message = itemId
    ? (state.meta?.phrases?.parse_retry_started || "正在重新解析这一项。请不要关掉这个程序。")
    : "开始解析。请不要关掉这个程序。";
  render();
  try {
    const options = { method: "POST" };
    if (itemId) {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify({ item_ids: [itemId] });
    }
    await api(`/api/projects/${id}/parse`, options);
    await loadDetail();
  } catch (err) {
    state.message = "";
    state.error = err.message;
  }
  render();
}

async function removeProject(id) {
  if (!window.confirm("确定删除这份标书？招标文件和解析结果会一起删掉。")) return;
  try {
    await api(`/api/projects/${id}`, { method: "DELETE" });
    if (state.currentId === id) {
      state.currentId = "";
      state.preview = null;
    }
    state.message = "已删除";
    await loadBase();
    await loadDetail();
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function renderLibrary(main) {
  const library = state.library;
  if (!library) {
    main.append(el("p", { class: "muted" }, ["正在读取知识库。"]));
    return;
  }
  const folderName = el("input", { type: "text", placeholder: "文件夹名称" });
  const folderSelect = el("select");
  folderSelect.append(el("option", { value: "" }, ["不放进文件夹"]));
  (library.folders || []).forEach((item) => {
    const option = el("option", { value: item.id }, [item.name]);
    if (item.id === state.libraryFolder) option.selected = true;
    folderSelect.append(option);
  });
  const fileInput = el("input", { type: "file", accept: (state.meta?.suffixes || []).join(",") });
  const keyword = el("input", { type: "text", placeholder: "关键词" });
  main.append(el("div", { class: "card col" }, [
    el("strong", {}, ["知识库"]),
    el("p", { class: "muted" }, [library.note || ""]),
    el("div", { class: "row" }, [
      folderName,
      el("button", { class: "btn", type: "button", onclick: () => createLibraryFolder(folderName) }, ["新建文件夹"]),
    ]),
    field("上传到", folderSelect),
    el("div", { class: "row" }, [
      fileInput,
      el("button", { class: "btn primary", type: "button", onclick: () => uploadLibraryDoc(folderSelect, fileInput) }, ["上传文档"]),
    ]),
  ]));
  const docs = library.docs || [];
  if (!docs.length) {
    main.append(el("p", { class: "muted" }, ["还没有文档。"]));
  } else {
    main.append(el("div", { class: "card" }, docs.map((doc) => {
      const folder = (library.folders || []).find((item) => item.id === doc.folder_id);
      return el("div", { class: "row" }, [
        el("span", {}, [`${folder ? folder.name + " / " : ""}${doc.name}（${doc.chars} 字）`]),
        el("button", { class: "btn", type: "button", onclick: () => viewLibraryDoc(doc.id) }, ["查看"]),
        el("button", { class: "btn", type: "button", onclick: () => deleteLibraryDoc(doc.id) }, ["删除"]),
      ]);
    })));
  }
  (library.folders || []).forEach((item) => {
    const used = docs.some((doc) => doc.folder_id === item.id);
    if (used) return;
    main.append(el("div", { class: "row" }, [
      el("span", { class: "muted" }, [item.name]),
      el("button", { class: "btn", type: "button", onclick: () => deleteLibraryFolder(item.id) }, ["删除空文件夹"]),
    ]));
  });
  if (state.libraryText) main.append(el("pre", { class: "preview" }, [state.libraryText]));
  main.append(el("div", { class: "card col" }, [
    el("strong", {}, ["全库检索"]),
    el("p", { class: "muted" }, [library.search_note || ""]),
    el("div", { class: "row" }, [
      keyword,
      el("button", { class: "btn", type: "button", onclick: () => searchLibrary(keyword) }, ["搜索"]),
    ]),
    ...(state.libraryHits || []).map((hit) => el("p", {}, [`${hit.name}：${hit.excerpt}`])),
  ]));
}

async function createLibraryFolder(input) {
  try {
    state.library = await api("/api/library/folders", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: input.value }),
    });
    state.message = "文件夹已建好";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function deleteLibraryFolder(id) {
  try {
    state.library = await api(`/api/library/folders/${id}`, { method: "DELETE" });
    state.message = "文件夹已删除";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function uploadLibraryDoc(folderSelect, input) {
  const file = input.files && input.files[0];
  if (!file) {
    state.error = "请先选择文档";
    render();
    return;
  }
  const form = new FormData();
  form.append("folder_id", folderSelect.value);
  form.append("file", file);
  try {
    state.library = await api("/api/library/docs", { method: "POST", body: form });
    state.libraryFolder = folderSelect.value;
    state.message = "文档已放进知识库";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function viewLibraryDoc(id) {
  try {
    const data = await api(`/api/library/docs/${id}`);
    state.libraryText = data.text || "";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function deleteLibraryDoc(id) {
  try {
    state.library = await api(`/api/library/docs/${id}`, { method: "DELETE" });
    state.libraryText = "";
    state.message = "文档已删除";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function searchLibrary(input) {
  try {
    const data = await api(`/api/library/search?q=${encodeURIComponent(input.value || "")}`);
    state.libraryHits = data.hits || [];
    state.message = state.libraryHits.length ? `找到 ${state.libraryHits.length} 条` : "没有找到";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function renderTemplates(main) {
  const pack = state.meta?.templates;
  if (!pack) {
    main.append(el("p", { class: "muted" }, ["正在读取模板。"]));
    return;
  }
  main.append(el("div", { class: "card" }, [
    el("strong", {}, ["模版设置"]),
    el("p", { class: "muted" }, [pack.note || ""]),
  ]));
  (pack.items || []).forEach((item) => {
    const editing = state.templateEdit === item.id && !item.preset;
    main.append(el("div", { class: "card col" }, [
      el("strong", {}, [item.preset ? `${item.label}（系统）` : `${item.label}（我的）`]),
      el("p", { class: "muted" }, [`${item.font_name}，正文 ${item.body_size_pt} 磅，纸张 ${item.page}${item.landscape ? " 横向" : ""}`]),
      el("div", { class: "row" }, [
        el("button", { class: "btn", type: "button", onclick: () => copyTemplate(item) }, ["复制"]),
        item.preset ? null : el("button", { class: "btn", type: "button", onclick: () => { state.templateEdit = item.id; render(); } }, ["修改"]),
        item.preset ? null : el("button", { class: "btn", type: "button", onclick: () => deleteTemplate(item.id) }, ["删除"]),
      ].filter(Boolean)),
      editing ? templateForm(item) : null,
    ].filter(Boolean)));
  });
}

function templateForm(item) {
  const label = el("input", { type: "text", value: item.label || "" });
  const font = el("input", { type: "text", value: item.font_name || "" });
  const body = el("input", { type: "number", value: item.body_size_pt || 12 });
  const headings = el("input", { type: "text", value: (item.heading_sizes_pt || []).join(",") });
  const margin = el("input", { type: "number", value: item.margin_mm || 25 });
  const header = el("input", { type: "text", value: item.header || "" });
  const footer = el("input", { type: "text", value: item.footer || "" });
  const page = el("select");
  (state.meta?.templates?.pages || []).forEach((paper) => {
    const option = el("option", { value: paper.id }, [paper.label]);
    if (paper.id === item.page) option.selected = true;
    page.append(option);
  });
  const landscape = el("input", { type: "checkbox" });
  landscape.checked = !!item.landscape;
  return el("div", { class: "col" }, [
    field("名称", label),
    field("字体", font),
    field("正文字号", body),
    field("标题字号，用逗号分开", headings),
    field("页边距（毫米）", margin),
    field("纸张", page),
    el("label", { class: "line" }, [landscape, "横向"]),
    field("页眉", header),
    field("页脚", footer),
    el("button", {
      class: "btn primary",
      type: "button",
      onclick: () => saveTemplate(item.id, { label, font, body, headings, margin, page, landscape, header, footer }),
    }, ["保存模板"]),
  ]);
}

async function copyTemplate(item) {
  try {
    state.meta.templates = await api("/api/templates/copy", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: item.id, label: `${item.label} 副本` }),
    });
    state.message = "已复制成我的模板";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function saveTemplate(id, form) {
  try {
    state.meta.templates = await api(`/api/templates/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        label: form.label.value,
        font_name: form.font.value,
        body_size_pt: Number(form.body.value || 0),
        heading_sizes_pt: form.headings.value,
        margin_mm: Number(form.margin.value || 0),
        page: form.page.value,
        landscape: form.landscape.checked,
        header: form.header.value,
        footer: form.footer.value,
      }),
    });
    state.templateEdit = "";
    state.message = "模板已保存";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

async function deleteTemplate(id) {
  try {
    state.meta.templates = await api(`/api/templates/${id}`, { method: "DELETE" });
    if (state.templateEdit === id) state.templateEdit = "";
    state.message = "模板已删除";
    state.error = "";
  } catch (err) {
    state.error = err.message;
  }
  render();
}

function render() {
  renderNew();
  renderList();
  const main = document.getElementById("main");
  const current = project();
  main.replaceChildren();
  main.append(el("div", { class: "top" }, [
    el("div", {}, [
      el("h1", {}, [current?.name || "标书"]),
      el("p", { class: "muted" }, ["在「模块」里关闭 BidWare，这个程序才会停。"]),
    ]),
    el("div", { class: "row" }, [
      current ? el("button", { class: "btn", type: "button", onclick: () => removeProject(current.id) }, ["删除这份标书"]) : el("span"),
    ]),
  ]));
  if (state.error) main.append(el("p", { class: "err" }, [state.error]));
  if (state.message) main.append(el("p", { class: "ok" }, [state.message]));
  if (state.panel === "model") renderSettingsPanel(main);
  else if (state.panel === "bidder") renderBidder(main);
  else if (state.panel === "library") renderLibrary(main);
  else if (state.panel === "template") renderTemplates(main);
  else if (state.panel === "duplicate") renderDuplicate(main);
  else if (state.panel === "reject") renderReject(main);
  else renderFlow(main);
  const settingsBox = main.querySelector(".card.col");
  if (state.panel === "flow" && steps().find((item) => item.id === project()?.step)?.view === "settings" && settingsBox) {
    settingsBox.dataset.settings = "1";
    const selects = settingsBox.querySelectorAll("select");
    const numbers = settingsBox.querySelectorAll("input[type='number']");
    const box = settingsBox.querySelector("input[type='checkbox']");
    if (selects[0]) selects[0].dataset.field = "mode";
    if (selects[1]) selects[1].dataset.field = "missing";
    if (selects[2]) selects[2].dataset.field = "source";
    if (selects[3]) selects[3].dataset.field = "figure-mode";
    if (selects[4]) selects[4].dataset.field = "figure-layout";
    if (selects[5]) selects[5].dataset.field = "template";
    if (numbers[0]) numbers[0].dataset.field = "min";
    if (numbers[1]) numbers[1].dataset.field = "max";
    if (numbers[2]) numbers[2].dataset.field = "section-words";
    if (numbers[3]) numbers[3].dataset.field = "ratio";
    if (box && !box.dataset.field) box.dataset.field = "anonymous";
  }
}

function bindSideLinks() {
  document.getElementById("open-model").onclick = async () => {
    state.panel = "model";
    try {
      state.settings = await api("/api/settings/model");
      state.imageSettings = await api("/api/settings/image");
    } catch (err) {
      state.error = err.message;
    }
    render();
  };
  document.getElementById("open-library").onclick = async () => {
    state.panel = "library";
    state.message = "";
    state.error = "";
    try {
      state.library = await api("/api/library");
    } catch (err) {
      state.error = err.message;
    }
    render();
  };
  document.getElementById("open-template").onclick = async () => {
    state.panel = "template";
    state.message = "";
    state.error = "";
    try {
      state.meta.templates = await api("/api/templates");
    } catch (err) {
      state.error = err.message;
    }
    render();
  };
  document.getElementById("open-bidder").onclick = async () => {
    state.panel = "bidder";
    state.error = "";
    try {
      state.credential = await api("/api/credential");
    } catch (err) {
      state.error = err.message;
    }
    render();
  };
  document.getElementById("open-duplicate").onclick = async () => {
    state.panel = "duplicate";
    state.error = "";
    try {
      state.duplicate = await api("/api/duplicate");
    } catch (err) {
      state.error = err.message;
    }
    render();
  };
  document.getElementById("open-reject").onclick = async () => {
    state.panel = "reject";
    state.error = "";
    try {
      state.reject = await api("/api/reject");
    } catch (err) {
      state.error = err.message;
    }
    render();
  };
  document.getElementById("open-flow").onclick = () => {
    state.panel = "flow";
    state.message = "";
    render();
  };
}

loadBase()
  .then(loadDetail)
  .then(() => {
    bindSideLinks();
    render();
  })
  .catch((err) => {
    document.getElementById("main").replaceChildren(el("p", { class: "err" }, [err.message]));
  });
