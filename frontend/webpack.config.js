"use strict";
const path = require("path");
const webpack = require('webpack');
const { EsbuildPlugin } = require('esbuild-loader');

// SOURCE_MAPS=0 builds without source maps (Dockerfile.release); default keeps them.
const sourceMaps = process.env.SOURCE_MAPS !== "0";

// `monaco-editor` -> the global `monaco` of the prebuilt build. A deep import
// (`monaco-editor/esm/...`) would bundle a second copy of Monaco internals whose state
// (services, models, themes) is not shared with that global, so it fails the build.
function monacoExternal({ request }, callback) {
    if (request === "monaco-editor") {
        return callback(null, "monaco");
    }
    if (request && request.startsWith("monaco-editor/")) {
        return callback(new Error(
            `Deep import "${request}" is not supported: Monaco is loaded prebuilt as the global ` +
            "`monaco` (static/index.html), and a deep import would bundle a second Monaco copy " +
            "with separate state. Import from \"monaco-editor\" instead."
        ));
    }
    return callback();
}

module.exports = {
    entry: {
        main: ["./index.tsx", "./styles/base.css"],
    },
    output: {
        path: path.resolve(__dirname) + "/static/",
        filename: "[name].js",
        chunkFilename: "[name].js",
        library: ["mrgr", "[name]"],
        sourceMapFilename: "[file].map",
    },
    module: {
        rules: [
            {
                test: /\.m?js$/,
                resolve: { fullySpecified: false },
            },
            {
                test: /\.css$/,
                use: ["style-loader", "css-loader"]
            },
            {
                test: /.jsx?$/,
                exclude: /node_modules/,
                loader: "babel-loader"
            },
            {
                test: /\.tsx?$/,
                exclude: /node_modules/,
                loader: "babel-loader",
            }
        ]
    },
    // Monaco is not bundled: static/index.html loads the prebuilt monaco-editor/min build
    // (served under /vs) before main.js, and every `import ... from "monaco-editor"`
    // resolves to its global `monaco`.
    externals: [monacoExternal],
    resolve: {
        extensions: [".js", ".jsx", ".ts", ".tsx"],
        alias: {
            "@": path.resolve(__dirname),
            // one React for everything (virtua pulled a second copy into the bundle: invalid hook call)
            "react": path.dirname(require.resolve("react/package.json")),
            "react-dom": path.dirname(require.resolve("react-dom/package.json"))
        },
        fallback: {
            path: require.resolve("path-browserify")
        }
    },
    plugins: [
        new webpack.DefinePlugin({
            __MODE__: JSON.stringify(process.env.MODE || "prod")
        }),
    ],
    mode: process.env.MODE == "dev" ? "development" : "production",
    devtool: sourceMaps ? 'source-map' : false,
    cache: {
        type: 'filesystem',
        // separate cache per source-map setting
        name: `${process.env.MODE == "dev" ? "development" : "production"}-${sourceMaps ? "maps" : "nomaps"}`,
        // a config change (e.g. externals) invalidates the cache
        buildDependencies: { config: [__filename] },
        // writes to node_modules/.cache/webpack/ — matched by Dockerfile.prod BuildKit mount
    },
    optimization: {
        // esbuild minifies the bundle in a fraction of terser's time and memory;
        // terser on the large editor chunk dominated the production build.
        minimizer: [new EsbuildPlugin({ target: 'es2019' })],
        splitChunks: {
            chunks: 'all',
            cacheGroups: {
                default: false,
                defaultVendors: false,
            },
        },
    },
};
