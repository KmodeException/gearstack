/** Tailwind CSS - configuracion de GearStack.
 *
 * El CSS compilado (static/css/tailwind.css) se versiona en el repo, asi
 * que ni el build de la imagen Docker ni el deploy necesitan Node.
 * Para recompilarlo despues de tocar una plantilla:
 *
 *     npm install
 *     npm run css
 */
module.exports = {
    content: [
        "./templates/**/*.html",
        "./static/js/**/*.js",
    ],
    theme: {
        extend: {
            colors: {
                brand: {
                    50: "#eef2ff",
                    100: "#e0e7ff",
                    200: "#c7d2fe",
                    300: "#a5b4fc",
                    400: "#818cf8",
                    500: "#6366f1",
                    600: "#4f46e5",
                    700: "#4338ca",
                    800: "#3730a3",
                    900: "#312e81",
                    950: "#1e1b4b",
                },
            },
        },
    },
    // Las insignias de estado llegan desde Python (Item.status_badge_class),
    // asi que el purgado de clases no las encuentra en las plantillas.
    safelist: [
        "bg-emerald-100", "text-emerald-800", "ring-emerald-200",
        "bg-amber-100", "text-amber-800", "ring-amber-200",
        "bg-sky-100", "text-sky-800", "ring-sky-200",
        "bg-rose-100", "text-rose-800", "ring-rose-200",
        "bg-slate-100", "text-slate-700", "ring-slate-200",
        "ring-1", "ring-inset",
    ],
    plugins: [],
};
