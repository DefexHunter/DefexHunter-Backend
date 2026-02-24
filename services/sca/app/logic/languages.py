"""Supported languages and their CodeQL configurations."""

LANGUAGE_CONFIG = {
    "java": {
        "name": "Java/Kotlin",
        "codeql_lang": "java",
        "queries": "codeql/java-queries:codeql-suites/java-security-and-quality.qls",
        "extensions": [".java", ".kt"],
        "buildless": True,
    },
    "javascript": {
        "name": "JavaScript/TypeScript",
        "codeql_lang": "javascript",
        "queries": "codeql/javascript-queries:codeql-suites/javascript-security-and-quality.qls",
        "extensions": [".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"],
        "buildless": False,
    },
    "python": {
        "name": "Python",
        "codeql_lang": "python",
        "queries": "codeql/python-queries:codeql-suites/python-security-and-quality.qls",
        "extensions": [".py"],
        "buildless": False,
    },
    "cpp": {
        "name": "C/C++",
        "codeql_lang": "cpp",
        "queries": "codeql/cpp-queries:codeql-suites/cpp-security-and-quality.qls",
        "extensions": [".c", ".cpp", ".cc", ".cxx", ".h", ".hpp", ".hxx"],
        "buildless": True,
    },
    "csharp": {
        "name": "C#",
        "codeql_lang": "csharp",
        "queries": "codeql/csharp-queries:codeql-suites/csharp-security-and-quality.qls",
        "extensions": [".cs"],
        "buildless": True,
    },
    "go": {
        "name": "Go",
        "codeql_lang": "go",
        "queries": "codeql/go-queries:codeql-suites/go-security-and-quality.qls",
        "extensions": [".go"],
        "buildless": True,
    },
    "ruby": {
        "name": "Ruby",
        "codeql_lang": "ruby",
        "queries": "codeql/ruby-queries:codeql-suites/ruby-security-and-quality.qls",
        "extensions": [".rb", ".erb"],
        "buildless": False,
    },
    "swift": {
        "name": "Swift",
        "codeql_lang": "swift",
        "queries": "codeql/swift-queries:codeql-suites/swift-security-and-quality.qls",
        "extensions": [".swift"],
        "buildless": True,
    },
}
