#ifndef slic3r_Geometry_VoronoiCTypes_hpp_
#define slic3r_Geometry_VoronoiCTypes_hpp_

#include <boost/polygon/detail/voronoi_ctypes.hpp>

#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <utility>

#if defined(_MSC_VER) && !defined(__clang__)
#include <intrin.h>
#endif

// Number types for boost::polygon::voronoi_builder that give the very results of its default ones, only faster. The builder
// falls back to exact arithmetic for many of the events of nearly parallel walls, where it spends most of its time.
namespace Slic3r::Geometry::VoronoiCTypes {

// a * b + addend + carry, which fits 128 bits. The high half goes to the carry.
inline uint64_t multiply_add(uint64_t a, uint64_t b, uint64_t addend, uint64_t &carry)
{
#if defined(_MSC_VER) && !defined(__clang__)
#if defined(_M_ARM64)
    uint64_t low = a * b, high = __umulh(a, b);
#else
    uint64_t high, low = _umul128(a, b, &high);
#endif
    low += addend;
    high += low < addend;
    low += carry;
    high += low < carry;
    carry = high;
    return low;
#else
    const unsigned __int128 product = static_cast<unsigned __int128>(a) * b + addend + carry;
    carry                           = uint64_t(product >> 64);
    return uint64_t(product);
#endif
}

// Signed big integer without its own memory, as boost::polygon::detail::extended_int, but made of 64 bit limbs.
class WideInt
{
public:
    WideInt() = default;
    WideInt(int32_t value) : WideInt(int64_t(value)) {}
    WideInt(int64_t value) : m_size(value != 0), m_negative(value < 0) { m_limbs[0] = value < 0 ? uint64_t(0) - uint64_t(value) : uint64_t(value); }
    WideInt(const WideInt &other) { *this = other; }
    WideInt &operator=(const WideInt &other)
    {
        if (this != &other) {
            m_size     = other.m_size;
            m_negative = other.m_negative;
            for (uint32_t i = 0; i < m_size; ++i)
                m_limbs[i] = other.m_limbs[i];
        }
        return *this;
    }

    bool is_pos() const { return m_size > 0 && !m_negative; }
    bool is_neg() const { return m_size > 0 && m_negative; }
    bool is_zero() const { return m_size == 0; }

    WideInt operator-() const
    {
        WideInt out(*this);
        out.m_negative = !m_negative;
        return out;
    }

    friend WideInt operator+(const WideInt &a, const WideInt &b) { return sum(a, b, b.m_negative); }
    friend WideInt operator-(const WideInt &a, const WideInt &b) { return sum(a, b, !b.m_negative); }

    friend WideInt operator*(const WideInt &a, const WideInt &b)
    {
        WideInt out;
        if (a.m_size == 0 || b.m_size == 0)
            return out;
        assert(a.m_size + b.m_size <= max_limbs);
        for (uint32_t i = 0; i < b.m_size; ++i)
            out.m_limbs[i] = 0;
        for (uint32_t i = 0; i < a.m_size; ++i) {
            uint64_t carry = 0;
            for (uint32_t j = 0; j < b.m_size; ++j)
                out.m_limbs[i + j] = multiply_add(a.m_limbs[i], b.m_limbs[j], out.m_limbs[i + j], carry);
            out.m_limbs[i + b.m_size] = carry;
        }
        out.m_size = a.m_size + b.m_size;
        out.m_size -= out.m_limbs[out.m_size - 1] == 0;
        out.m_negative = a.m_negative != b.m_negative;
        return out;
    }

    // The value as a floating point number and a power of two. It is rounded as extended_int rounds it, from its three
    // highest 32 bit digits, because the diagram depends on it.
    std::pair<double, int> p() const
    {
        if (m_size == 0)
            return { 0., 0 };
        const uint64_t         top    = m_limbs[m_size - 1];
        const size_t           digits = 2 * size_t(m_size) - ((top >> 32) == 0);
        constexpr double       base   = 4294967296.;
        std::pair<double, int> out;
        if (digits == 1)
            out = { double(digit(0)), 0 };
        else if (digits == 2)
            out = { double(digit(1)) * base + double(digit(0)), 0 };
        else {
            out.first  = double(digit(digits - 1)) * base + double(digit(digits - 2));
            out.first  = out.first * base + double(digit(digits - 3));
            out.second = int((digits - 3) * 32);
        }
        if (m_negative)
            out.first = -out.first;
        return out;
    }

private:
    // Enough for the largest product of 32 bit coordinates that the builder forms.
    static constexpr uint32_t max_limbs = 40;

    uint32_t digit(size_t i) const { return uint32_t(m_limbs[i / 2] >> (32 * (i % 2))); }

    static int compare_magnitude(const WideInt &a, const WideInt &b)
    {
        if (a.m_size != b.m_size)
            return a.m_size < b.m_size ? -1 : 1;
        for (uint32_t i = a.m_size; i-- > 0;)
            if (a.m_limbs[i] != b.m_limbs[i])
                return a.m_limbs[i] < b.m_limbs[i] ? -1 : 1;
        return 0;
    }

    // a + b, where b takes the given sign.
    static WideInt sum(const WideInt &a, const WideInt &b, bool b_negative)
    {
        WideInt out;
        if (a.m_negative == b_negative || a.m_size == 0 || b.m_size == 0) {
            const WideInt &longer  = a.m_size >= b.m_size ? a : b;
            const WideInt &shorter = a.m_size >= b.m_size ? b : a;
            uint64_t       carry   = 0;
            for (uint32_t i = 0; i < longer.m_size; ++i) {
                const uint64_t addend  = i < shorter.m_size ? shorter.m_limbs[i] : 0;
                const uint64_t partial = longer.m_limbs[i] + addend;
                const uint64_t total   = partial + carry;
                carry                  = uint64_t(partial < addend) | uint64_t(total < partial);
                out.m_limbs[i]         = total;
            }
            out.m_size = longer.m_size;
            if (carry != 0) {
                assert(out.m_size < max_limbs);
                out.m_limbs[out.m_size++] = carry;
            }
            out.m_negative = a.m_size == 0 ? b_negative : a.m_negative;
            return out;
        }
        const int order = compare_magnitude(a, b);
        if (order == 0)
            return out;
        const WideInt &larger  = order > 0 ? a : b;
        const WideInt &smaller = order > 0 ? b : a;
        uint64_t       borrow  = 0;
        for (uint32_t i = 0; i < larger.m_size; ++i) {
            const uint64_t subtrahend = i < smaller.m_size ? smaller.m_limbs[i] : 0;
            const uint64_t partial    = larger.m_limbs[i] - subtrahend;
            out.m_limbs[i]            = partial - borrow;
            borrow                    = uint64_t(larger.m_limbs[i] < subtrahend) | uint64_t(partial < borrow);
        }
        out.m_size = larger.m_size;
        while (out.m_limbs[out.m_size - 1] == 0)
            --out.m_size;
        out.m_negative = order > 0 ? a.m_negative : b_negative;
        return out;
    }

    uint64_t m_limbs[max_limbs];
    uint32_t m_size{ 0 };
    bool     m_negative{ false };
};

inline bool is_pos(const WideInt &value) { return value.is_pos(); }
inline bool is_neg(const WideInt &value) { return value.is_neg(); }
inline bool is_zero(const WideInt &value) { return value.is_zero(); }

// Floating point number with an exponent of its own, as boost::polygon::detail::extended_exponent_fpt, but without calling the
// C library for each operation.
class WideExponentDouble
{
public:
    explicit WideExponentDouble(double value, int exponent = 0)
    {
        uint64_t bits;
        std::memcpy(&bits, &value, sizeof(bits));
        const int biased = int((bits >> 52) & 0x7FF);
        if (biased == 0 || biased == 0x7FF) {
            // Zero, subnormal or not finite.
            m_exponent = 0;
            m_value    = std::frexp(value, &m_exponent);
        } else {
            bits = (bits & ~(uint64_t(0x7FF) << 52)) | (uint64_t(1022) << 52);
            std::memcpy(&m_value, &bits, sizeof(bits));
            m_exponent = biased - 1022;
        }
        m_exponent += exponent;
    }

    bool is_pos() const { return m_value > 0; }
    bool is_neg() const { return m_value < 0; }
    bool is_zero() const { return m_value == 0; }

    WideExponentDouble operator-() const { return WideExponentDouble(-m_value, m_exponent); }

    WideExponentDouble operator+(const WideExponentDouble &other) const
    {
        if (m_value == 0. || other.m_exponent > m_exponent + max_significant_shift)
            return other;
        if (other.m_value == 0. || m_exponent > other.m_exponent + max_significant_shift)
            return *this;
        return m_exponent >= other.m_exponent ?
                   WideExponentDouble(shifted(m_value, m_exponent - other.m_exponent) + other.m_value, other.m_exponent) :
                   WideExponentDouble(shifted(other.m_value, other.m_exponent - m_exponent) + m_value, m_exponent);
    }
    WideExponentDouble operator-(const WideExponentDouble &other) const { return *this + -other; }
    WideExponentDouble operator*(const WideExponentDouble &other) const { return WideExponentDouble(m_value * other.m_value, m_exponent + other.m_exponent); }
    WideExponentDouble operator/(const WideExponentDouble &other) const { return WideExponentDouble(m_value / other.m_value, m_exponent - other.m_exponent); }

    WideExponentDouble sqrt() const
    {
        const bool odd = (m_exponent & 1) != 0;
        return WideExponentDouble(std::sqrt(odd ? m_value * 2. : m_value), (m_exponent - int(odd)) >> 1);
    }

    double d() const { return shifted(m_value, m_exponent); }

    // value * 2^exponent, as std::ldexp() has it.
    static double shifted(double value, int exponent)
    {
        // The value is zero or at least a half here, so that the product is not subnormal and hence exact.
        if (exponent < -1021 || exponent > 1023)
            return std::ldexp(value, exponent);
        const uint64_t bits = uint64_t(exponent + 1023) << 52;
        double         power;
        std::memcpy(&power, &bits, sizeof(power));
        return value * power;
    }

private:
    static constexpr int max_significant_shift = 54;

    double m_value;
    int    m_exponent;
};

inline bool               is_pos(const WideExponentDouble &value) { return value.is_pos(); }
inline bool               is_neg(const WideExponentDouble &value) { return value.is_neg(); }
inline bool               is_zero(const WideExponentDouble &value) { return value.is_zero(); }
inline WideExponentDouble get_sqrt(const WideExponentDouble &value) { return value.sqrt(); }

struct ToDouble
{
    template<typename T> double operator()(const T &value) const { return static_cast<double>(value); }
    double                      operator()(const WideInt &value) const
    {
        const auto [mantissa, exponent] = value.p();
        return WideExponentDouble::shifted(mantissa, exponent);
    }
    double operator()(const WideExponentDouble &value) const { return value.d(); }
};

struct ToWideExponentDouble
{
    WideExponentDouble operator()(const WideInt &value) const
    {
        const auto [mantissa, exponent] = value.p();
        return WideExponentDouble(mantissa, exponent);
    }
};

// Coordinate type traits for boost::polygon::voronoi_builder<int32_t>, with the circles as the library calculates them.
struct LibraryTraits
{
    using int_type               = boost::polygon::detail::int32;
    using int_x2_type            = boost::polygon::detail::int64;
    using uint_x2_type           = boost::polygon::detail::uint64;
    using big_int_type           = WideInt;
    using fpt_type               = double;
    using efpt_type              = WideExponentDouble;
    using ulp_cmp_type           = boost::polygon::detail::ulp_comparison<fpt_type>;
    using to_fpt_converter_type  = ToDouble;
    using to_efpt_converter_type = ToWideExponentDouble;
};

// The same with the circles of VoronoiCircles.hpp.
struct Traits : LibraryTraits
{};

} // namespace Slic3r::Geometry::VoronoiCTypes

#endif // slic3r_Geometry_VoronoiCTypes_hpp_
