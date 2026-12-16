#pragma once

#include "filesystem_path_policy.hpp"
#include "utf8_text.hpp"
#include <windows.h>
#include <objbase.h>
#include <algorithm>
#include <cwctype>
#include <fstream>

namespace MarkdownDraft {
namespace fs = std::filesystem;
using nlohmann::json;

inline bool reviewable(const std::string& text) {
    return std::none_of(text.begin(), text.end(), [](unsigned char byte) {
        return byte < 32 && byte != '\t' && byte != '\n' && byte != '\r';
    });
}

inline bool isMarkdown(const fs::path& path) {
    auto extension = path.extension().wstring();
    std::transform(extension.begin(), extension.end(), extension.begin(),
                   [](wchar_t letter) { return static_cast<wchar_t>(std::towlower(letter)); });
    return extension == L".md";
}

inline fs::path approvedPath(const std::string& raw, bool mustBeNew = false) {
    if (!reviewable(raw))
        throw std::runtime_error("Draft destination contains a control character.");
    const FilesystemPathPolicy policy;
    const auto resolved = policy.resolve(raw);
    if (!resolved.ok) throw std::runtime_error(resolved.message);
    if (!isMarkdown(resolved.path) || resolved.path.filename().wstring().find(L':') != std::wstring::npos)
        throw std::runtime_error("Review and save requires a regular .md path.");
    if (mustBeNew && GetFileAttributesW(resolved.path.c_str()) != INVALID_FILE_ATTRIBUTES)
        throw std::runtime_error("The draft destination already exists. Choose a new file path.");
    const auto authorized = policy.authorize(resolved.path, FilesystemAccess::CREATE);
    if (!authorized.ok) throw std::runtime_error(authorized.message);
    if (!fs::is_directory(authorized.path.parent_path()))
        throw std::runtime_error("The draft destination's folder does not exist.");
    return authorized.path;
}

inline json prepare(const json& decision) {
    const auto raw = decision.at("path").get<std::string>();
    const auto path = approvedPath(raw, true);

    const auto markdown = decision.at("markdown").get<std::string>();
    Utf8::require(markdown, "draft.markdown");
    if (markdown.find_first_not_of(" \t\r\n") == std::string::npos || markdown.size() > 64 * 1024 ||
        !reviewable(markdown))
        throw std::runtime_error("Supply a non-empty Markdown draft of at most 64 KiB without control characters.");

    json sources = json::array();
    const auto listed = decision.value("sources", json::array());
    if (!listed.is_array() || listed.size() > 50)
        throw std::runtime_error("Draft sources must be an array of at most 50 entries.");
    for (const auto& source : listed) {
        const auto title = source.at("title").get<std::string>();
        const auto url = source.at("url").get<std::string>();
        if (title.empty() || title.size() > 512 || url.empty() || url.size() > 2048 ||
            !reviewable(title) || !reviewable(url) ||
            title.find_first_of("\t\r\n") != std::string::npos ||
            url.find_first_of("\t\r\n") != std::string::npos)
            throw std::runtime_error("Each source needs a single-line title and reference.");
        sources.push_back({{"title", title}, {"url", url}});
    }
    return {{"path", Utf8::path(path)}, {"markdown", markdown}, {"sources", sources}};
}

inline bool matchesObservedReference(const json& facts, std::string_view reference) {
    if (facts.is_object()) {
        for (const auto* key : {"url", "href", "path", "resolved_path", "source_url"}) {
            const auto found = facts.find(key);
            if (found != facts.end() && found->is_string() &&
                found->get_ref<const std::string&>() == reference) return true;
        }
    }
    return (facts.is_object() || facts.is_array()) &&
           std::any_of(facts.begin(), facts.end(), [&](const auto& child) {
               return matchesObservedReference(child, reference);
           });
}

inline void saveAndVerify(const json& draft) {
    const auto path = Utf8::toPath(draft.at("path").get<std::string>());
    if (approvedPath(Utf8::path(path)) != path)
        throw std::runtime_error("The approved destination changed before the save.");
    const auto& markdown = draft.at("markdown").get_ref<const std::string&>();

    GUID id{};
    wchar_t suffix[40]{};
    if (FAILED(CoCreateGuid(&id)) || !StringFromGUID2(id, suffix, 40))
        throw std::runtime_error("Could not allocate a unique temporary draft name.");
    const auto staged = path.parent_path() / (std::wstring(L".nova-draft-") + suffix + L".tmp");
    const auto file = CreateFileW(staged.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW,
                                  FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE)
        throw std::runtime_error("Could not create a temporary file in the approved folder.");
    struct Cleanup {
        const fs::path& path;
        ~Cleanup() {
            std::error_code error;
            fs::remove(path, error);
        }
    } cleanup{staged};

    DWORD written = 0;
    const DWORD expected = static_cast<DWORD>(markdown.size());
    const bool ready = WriteFile(file, markdown.data(), expected, &written, nullptr) &&
                       written == expected && FlushFileBuffers(file);
    CloseHandle(file);
    if (!ready) throw std::runtime_error("The draft could not be written completely.");
    // Same-directory move, with no replace allowed even if the destination appeared after review.
    if (!MoveFileExW(staged.c_str(), path.c_str(), MOVEFILE_WRITE_THROUGH)) {
        const auto error = GetLastError();
        if (error == ERROR_ALREADY_EXISTS || error == ERROR_FILE_EXISTS)
            throw std::runtime_error("The destination now exists. Nothing was overwritten.");
        throw std::runtime_error("Could not create the draft at the approved destination.");
    }

    std::ifstream saved(path, std::ios::binary);
    std::string bytes(markdown.size(), '\0');
    if (!saved.read(bytes.data(), bytes.size()) || bytes != markdown || saved.peek() != std::char_traits<char>::eof())
        throw std::runtime_error("The file was created but its contents could not be verified.");
}
}
