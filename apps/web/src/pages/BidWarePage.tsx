import { useEffect, useState } from "react";

import { copyBidWareModel, startBidWare } from "@/api/client";

/** 工作台里的门：进入页面才启动 BidWare，界面用它自己的页面。 */
export function BidWarePage() {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const [hint, setHint] = useState("正在启动 BidWare…");

  useEffect(() => {
    let stop = false;
    startBidWare()
      .then((data) => {
        if (stop) return;
        setUrl(data.url);
        setHint("");
      })
      .catch((err: Error) => {
        if (!stop) {
          setHint("");
          setError(err.message);
        }
      });
    return () => {
      stop = true;
    };
  }, []);

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-[13px] text-[var(--muted)]">
          在「模块」里关闭 BidWare，这个程序才会停。只关标签不会停。
        </p>
        <button
          type="button"
          className="border border-[var(--line)] bg-[var(--paper)] px-3 py-1.5 text-[13px]"
          onClick={() => {
            copyBidWareModel()
              .then(() => setHint("已把工作台的模型抄到 BidWare。若页面已打开，到「模型设置」里能看到。"))
              .catch((err: Error) => setError(err.message));
          }}
        >
          抄工作台的模型
        </button>
      </div>
      {error ? <p className="whitespace-pre-wrap text-[13px] text-[var(--err)]">{error}</p> : null}
      {hint ? <p className="text-[13px] text-[var(--muted)]">{hint}</p> : null}
      {url ? <iframe title="BidWare" src={url} className="min-h-0 w-full flex-1 border border-[var(--line)] bg-white" /> : null}
    </div>
  );
}
