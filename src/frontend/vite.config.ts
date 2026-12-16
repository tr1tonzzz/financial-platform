import { defineConfig } from "vite";

// Gửi yêu cầu API về cùng địa chỉ gốc của trình duyệt khi chạy phát triển và xem thử bản build.
// Địa chỉ backend được lấy từ cấu hình chạy, không ghi cố định trong các màn hình React.
const proxy = {
  "/api": { target: process.env.FINANCIAL_API_URL || "http://127.0.0.1:8000" },
};
export default defineConfig({
  build: { outDir: "../../var/build/frontend", emptyOutDir: true },
  server: { port: 5173, strictPort: true, proxy },
  preview: { port: 4173, strictPort: true, proxy },
});
