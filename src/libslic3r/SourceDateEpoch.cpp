#include "SourceDateEpoch.hpp"

#include <charconv>
#include <cstdint>
#include <cstdlib>
#include <ctime>
#include <optional>
#include <string>
#include <system_error>

#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <boost/nowide/convert.hpp>
#endif

namespace Slic3r {

std::optional<std::string> environment_variable(const char *name)
{
#ifdef _WIN32
    // The process environment, not std::getenv: it also has values set after start-up, which the C runtime's copy does not.
    const std::wstring wide_name = boost::nowide::widen(name);
    std::wstring       value(64, L'\0');
    for (;;) {
        ::SetLastError(ERROR_SUCCESS);
        const DWORD size = ::GetEnvironmentVariableW(wide_name.c_str(), value.data(), DWORD(value.size()));
        if (size == 0 && ::GetLastError() != ERROR_SUCCESS)
            return std::nullopt;
        // The length if it fits, otherwise the size that it needs.
        const bool fits = size < value.size();
        value.resize(size);
        if (fits)
            return boost::nowide::narrow(value);
    }
#else
    const char *value = std::getenv(name);
    return value == nullptr ? std::nullopt : std::optional<std::string>(value);
#endif
}

std::optional<std::time_t> source_date_epoch()
{
    // The last second every platform's gmtime() accepts: Windows stops at the end of the year 3000.
    // A later time would make gmtime() return null.
    constexpr std::int64_t last_second = 32535215999;

    const std::optional<std::string> value = environment_variable("ORCA_SOURCE_DATE_EPOCH");
    if (!value)
        return std::nullopt;
    const char  *text    = value->c_str();
    const char  *end     = text + value->size();
    std::int64_t seconds = 0;
    const auto [parsed_to, error] = std::from_chars(text, end, seconds);
    if (error != std::errc() || parsed_to == text || parsed_to != end || seconds < 0 || seconds > last_second)
        return std::nullopt;
    return static_cast<std::time_t>(seconds);
}

} // namespace Slic3r
