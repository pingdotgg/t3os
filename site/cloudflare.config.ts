// https://t3os.dev is one static page. Cloudflare publishes it after each merge to main
// that changes site/. By hand: cd site && npx cf deploy ./public
export default {
  worker: {
    name: "t3os-site",
    compatibilityDate: "2026-12-01",
    domains: ["t3os.dev"],
  },
}
