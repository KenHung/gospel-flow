const { createApp } = Vue;

// Match the OS light/dark preference so the palette feels native.
const applyTheme = () => {
  const dark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
};
applyTheme();
if (window.matchMedia) {
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", applyTheme);
}

createApp({
  data() {
    return {
      guideHtml: "",
      loading: true,
      error: "",
    };
  },
  methods: {
    async loadGuide() {
      this.loading = true;
      this.error = "";
      try {
        const res = await fetch("./data/questions.md", { cache: "no-store" });
        if (!res.ok) throw new Error(`Guide request failed (${res.status}).`);
        const markdown = await res.text();
        this.guideHtml = marked.parse(markdown, { breaks: true });
      } catch (e) {
        this.error = `Unable to load question guide.${e.message ? ` ${e.message}` : ""}`;
      } finally {
        this.loading = false;
      }
    },
  },
  mounted() {
    this.loadGuide();
  },
}).mount("#app");
