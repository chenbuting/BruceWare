// pdfjs-dist 的 .mjs 入口没有自带类型声明，这里只声明本项目用到的部分。
declare module "pdfjs-dist/build/pdf.mjs" {
  export type PDFPageProxy = {
    getViewport(params: { scale: number }): { width: number; height: number };
    render(params: {
      canvasContext: CanvasRenderingContext2D;
      viewport: { width: number; height: number };
    }): { promise: Promise<void> };
  };

  export type PDFDocumentProxy = {
    numPages: number;
    getPage(page: number): Promise<PDFPageProxy>;
    destroy(): Promise<void>;
  };

  export const GlobalWorkerOptions: { workerSrc: string };

  export function getDocument(src: { data: Uint8Array }): { promise: Promise<PDFDocumentProxy> };
}
