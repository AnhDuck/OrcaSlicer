#ifndef slic3r_Geometry_VoronoiCircles_hpp_
#define slic3r_Geometry_VoronoiCircles_hpp_

#include <boost/polygon/detail/voronoi_ctypes.hpp>
#include <boost/polygon/detail/voronoi_predicates.hpp>
#include <boost/polygon/detail/voronoi_structures.hpp>

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <type_traits>
#include <utility>

#include "libslic3r/Geometry/VoronoiCTypes.hpp"

// The exact circles through three sites of a Voronoi diagram, as boost::polygon::detail::voronoi_predicates calculates them, to the
// last bit. The builder needs them when rounding could change the order of events, which is common between nearly parallel walls.
// Faster because the compiler knows how large each number can get, and because the square roots that the coordinates of a circle share
// are taken once.
namespace Slic3r::Geometry::VoronoiCTypes {

// Integer with an absolute value below 2^Bits, in two's complement.
template<int Bits> struct Int
{
    static constexpr int size = (Bits + 64) / 64;
    uint64_t             limb[size];

    Int() = default;
    explicit Int(int64_t value)
    {
        limb[0] = uint64_t(value);
        for (int i = 1; i < size; ++i)
            limb[i] = uint64_t(value >> 63);
    }
    uint64_t sign() const { return uint64_t(int64_t(limb[size - 1]) >> 63); }
    uint64_t at(int i) const { return i < size ? limb[i] : sign(); }
    bool     negative() const { return int64_t(limb[size - 1]) < 0; }
    bool     zero() const
    {
        uint64_t any = 0;
        for (int i = 0; i < size; ++i)
            any |= limb[i];
        return any == 0;
    }
};

template<int Bits> inline Int<Bits> negated(const Int<Bits> &a)
{
    Int<Bits> out;
    uint64_t  carry = 1;
    for (int i = 0; i < Int<Bits>::size; ++i) {
        out.limb[i] = ~a.limb[i] + carry;
        carry &= uint64_t(out.limb[i] == 0);
    }
    return out;
}

template<int A, int B> inline auto operator+(const Int<A> &a, const Int<B> &b)
{
    Int<std::max(A, B) + 1> out;
    uint64_t                carry = 0;
    for (int i = 0; i < out.size; ++i) {
        const uint64_t partial = a.at(i) + b.at(i);
        out.limb[i]            = partial + carry;
        carry                  = uint64_t(partial < a.at(i)) | uint64_t(out.limb[i] < partial);
    }
    return out;
}

template<int A, int B> inline auto operator-(const Int<A> &a, const Int<B> &b)
{
    Int<std::max(A, B) + 1> out;
    uint64_t                borrow = 0;
    for (int i = 0; i < out.size; ++i) {
        const uint64_t partial = a.at(i) - b.at(i);
        out.limb[i]            = partial - borrow;
        borrow                 = uint64_t(a.at(i) < b.at(i)) | uint64_t(partial < borrow);
    }
    return out;
}

template<int A, int B> inline auto operator*(const Int<A> &a, const Int<B> &b)
{
    constexpr int n = Int<A>::size, m = Int<B>::size;
    Int<A + B>    out;
    if constexpr (Int<A + B>::size == 1) {
        out.limb[0] = a.limb[0] * b.limb[0];
    } else {
        uint64_t product[n + m] = {};
        for (int i = 0; i < n; ++i) {
            uint64_t carry = 0;
            for (int j = 0; j < m; ++j)
                product[i + j] = multiply_add(a.limb[i], b.limb[j], product[i + j], carry);
            product[i + m] = carry;
        }
        // The limbs were taken as unsigned: a negative number is 2^(64 size) too large.
        const auto correct = [&product](const auto &number, uint64_t mask, int from) {
            uint64_t borrow = 0;
            for (int i = 0; i < number.size; ++i) {
                const uint64_t subtrahend = number.limb[i] & mask;
                const uint64_t partial    = product[from + i] - subtrahend;
                const uint64_t total      = partial - borrow;
                borrow                    = uint64_t(product[from + i] < subtrahend) | uint64_t(partial < borrow);
                product[from + i]         = total;
            }
        };
        correct(b, a.sign(), n);
        correct(a, b.sign(), m);
        for (int i = 0; i < out.size; ++i)
            out.limb[i] = product[i];
    }
    return out;
}

template<int Bits> inline Int<Bits + 1> twice(const Int<Bits> &a)
{
    Int<Bits + 1> out;
    uint64_t      below = 0;
    for (int i = 0; i < out.size; ++i) {
        out.limb[i] = a.at(i) << 1 | below >> 63;
        below       = a.at(i);
    }
    return out;
}

// Rounded as WideInt::p() does it, from the three highest 32 bit digits.
template<int Bits> inline std::pair<double, int> rounded(const Int<Bits> &a)
{
    const uint64_t sign = a.sign();
    uint64_t       limb[Int<Bits>::size];
    uint64_t       carry = sign & 1;
    for (int i = 0; i < a.size; ++i) {
        limb[i] = (a.limb[i] ^ sign) + carry;
        carry &= uint64_t(limb[i] == 0);
    }
    int top = a.size - 1;
    while (top > 0 && limb[top] == 0)
        --top;
    constexpr double base = 4294967296.;
    double           value;
    int              exponent = 0;
    if (top == 0) {
        const uint64_t high = limb[0] >> 32, low = limb[0] & 0xFFFFFFFF;
        value = double(int64_t(high)) * base + double(int64_t(low));
    } else {
        // Three digits, of which the highest is not zero.
        const bool     half   = limb[top] >> 32 == 0;
        const uint64_t first  = half ? limb[top] : limb[top] >> 32;
        const uint64_t second = half ? limb[top - 1] >> 32 : limb[top] & 0xFFFFFFFF;
        const uint64_t third  = half ? limb[top - 1] & 0xFFFFFFFF : limb[top - 1] >> 32;
        value                 = (double(int64_t(first)) * base + double(int64_t(second))) * base + double(int64_t(third));
        exponent              = 64 * top - (half ? 64 : 32);
    }
    return { sign ? -value : value, exponent };
}

template<int Bits> inline WideExponentDouble wide(const Int<Bits> &a)
{
    const auto [value, exponent] = rounded(a);
    return WideExponentDouble(value, exponent);
}

template<int Bits> inline double to_double(const Int<Bits> &a)
{
    const auto [value, exponent] = rounded(a);
    return WideExponentDouble::shifted(value, exponent);
}

// A number under a square root, with the root.
template<int Bits> struct Under
{
    explicit Under(const Int<Bits> &value) : value(value), root(wide(value).sqrt()) {}
    Int<Bits>          value;
    WideExponentDouble root;
};
struct One
{};

template<int A, int B> inline auto times(const Int<A> &a, const Under<B> &b) { return a * b.value; }
template<int A> inline const Int<A> &times(const Int<A> &a, One) { return a; }

// a * sqrt(b)
template<typename A, typename B> struct Term
{
    Term(const A &a, const B &b) : a(a), b(b) {}
    const A &a;
    const B &b;
    WideExponentDouble rounded() const
    {
        if constexpr (std::is_same_v<B, One>)
            return wide(a);
        else
            return wide(a) * b.root;
    }
    auto square() const { return times(a * a, b); }
};

inline bool same_sign(const WideExponentDouble &a, const WideExponentDouble &b) { return (!a.is_neg() && !b.is_neg()) || (!a.is_pos() && !b.is_pos()); }

// The sum of two terms. Of different sign, they are not subtracted but the difference of their squares is divided by it, which keeps the digits.
template<typename T1, typename T2> inline WideExponentDouble sum(const T1 &t1, const T2 &t2)
{
    const WideExponentDouble a = t1.rounded(), b = t2.rounded();
    return same_sign(a, b) ? a + b : wide(t1.square() - t2.square()) / (a - b);
}

// b12 is the product of what is under the first two roots.
template<typename T1, typename T2, typename T3, typename B12>
inline WideExponentDouble sum(const T1 &t1, const T2 &t2, const T3 &t3, const B12 &b12)
{
    const WideExponentDouble a = sum(t1, t2), b = t3.rounded();
    if (same_sign(a, b))
        return a + b;
    const auto rest  = t1.square() + t2.square() - t3.square();
    const auto mixed = twice(t1.a * t2.a);
    return sum(Term(rest, One()), Term(mixed, b12)) / (a - b);
}

// The fourth term has no root.
template<typename T1, typename T2, typename T3, typename A4, typename B12>
inline WideExponentDouble sum(const T1 &t1, const T2 &t2, const T3 &t3, const A4 &a4, const B12 &b12)
{
    const One                one;
    const Term<A4, One>      t4(a4, one);
    const WideExponentDouble a = sum(t1, t2), b = sum(t3, t4);
    if (same_sign(a, b))
        return a + b;
    const auto rest     = (t1.square() + t2.square()) - (t3.square() + t4.square());
    const auto mixed_12 = twice(t1.a * t2.a);
    const auto mixed_34 = negated(twice(t3.a * a4));
    return sum(Term(rest, one), Term(mixed_12, b12), Term(mixed_34, t3.b), b12) / (a - b);
}

template<typename Site, typename Circle> struct ExactCircles
{
    static constexpr int coordinate = 32;

    static int64_t longest(const Site &site)
    {
        return std::max(std::abs(int64_t(site.x1()) - int64_t(site.x0())), std::abs(int64_t(site.y1()) - int64_t(site.y0())));
    }

    static void three_segments(const Site &s1, const Site &s2, const Site &s3, Circle &circle, bool want_x, bool want_y, bool want_lower)
    {
        // Nearly all segments are shorter than a millimeter.
        if (std::max({ longest(s1), longest(s2), longest(s3) }) < int64_t(1) << 20)
            three_segments<20>(s1, s2, s3, circle, want_x, want_y, want_lower);
        else
            three_segments<33>(s1, s2, s3, circle, want_x, want_y, want_lower);
    }

    static void point_and_segments(const Site &point, const Site &s1, const Site &s2, int point_index, Circle &circle, bool want_x, bool want_y, bool want_lower)
    {
        if (std::max(longest(s1), longest(s2)) < int64_t(1) << 20)
            point_and_segments<20>(point, s1, s2, point_index, circle, want_x, want_y, want_lower);
        else
            point_and_segments<33>(point, s1, s2, point_index, circle, want_x, want_y, want_lower);
    }

private:
    template<int L> static void three_segments(const Site &s1, const Site &s2, const Site &s3, Circle &circle, bool want_x, bool want_y, bool want_lower)
    {
        const auto along_x = [](const Site &s) { return Int<L>(int64_t(s.x1()) - int64_t(s.x0())); };
        const auto along_y = [](const Site &s) { return Int<L>(int64_t(s.y1()) - int64_t(s.y0())); };
        const auto moment  = [](const Site &s) {
            return Int<std::min(L + coordinate + 1, 63)>(int64_t(s.x0()) * int64_t(s.y1()) - int64_t(s.y0()) * int64_t(s.x1()));
        };
        const Int<L>     a[3] = { along_x(s1), along_x(s2), along_x(s3) };
        const Int<L>     b[3] = { along_y(s1), along_y(s2), along_y(s3) };
        const auto       c1 = moment(s1), c2 = moment(s2), c3 = moment(s3);
        const Under      b1(a[0] * a[0] + b[0] * b[0]), b2(a[1] * a[1] + b[1] * b[1]), b3(a[2] * a[2] + b[2] * b[2]);
        const Under      b12(b1.value * b2.value);
        const auto       total = [&](const auto &a1, const auto &a2, const auto &a3) { return sum(Term(a1, b1), Term(a2, b2), Term(a3, b3), b12).d(); };
        const double     denom = total(a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]);
        if (want_y)
            circle.y(total(b[1] * c3 - b[2] * c2, b[2] * c1 - b[0] * c3, b[0] * c2 - b[1] * c1) / denom);
        if (want_x || want_lower) {
            const auto a1 = a[1] * c3 - a[2] * c2, a2 = a[2] * c1 - a[0] * c3, a3 = a[0] * c2 - a[1] * c1;
            if (want_x)
                circle.x(total(a1, a2, a3) / denom);
            if (want_lower) {
                const auto a4 = a1 * b[0] + a2 * b[1] + a3 * b[2];
                circle.lower_x(sum(Term(a1, b1), Term(a2, b2), Term(a3, b3), a4, b12).d() / denom);
            }
        }
    }

    template<int L>
    static void point_and_segments(const Site &point, const Site &s1, const Site &s2, int point_index, Circle &circle, bool want_x, bool want_y, bool want_lower)
    {
        using Coordinate      = Int<coordinate>;
        const auto &start1    = s1.point1();
        const auto &end1      = s1.point0();
        const auto &start2    = s2.point0();
        const auto &end2      = s2.point1();
        const auto  between   = [](int32_t to, int32_t from) { return Int<33>(int64_t(to) - int64_t(from)); };
        const Int<L> a[2]     = { Int<L>(int64_t(end1.x()) - int64_t(start1.x())), Int<L>(int64_t(end2.x()) - int64_t(start2.x())) };
        const Int<L> b[2]     = { Int<L>(int64_t(end1.y()) - int64_t(start1.y())), Int<L>(int64_t(end2.y()) - int64_t(start2.y())) };
        const auto  orientation = a[1] * b[0] - a[0] * b[1];
        const One   one;
        if (orientation.zero()) {
            const Under  length(a[0] * a[0] + b[0] * b[0]);
            const double denom = 2. * to_double(length.value);
            const auto   c     = b[0] * between(start2.x(), start1.x()) - a[0] * between(start2.y(), start1.y());
            const auto   dx    = a[0] * between(point.y(), start1.y()) - b[0] * between(point.x(), start1.x());
            const auto   dy    = b[0] * between(point.x(), start2.x()) - a[0] * between(point.y(), start2.y());
            const Under  product(dx * dy);
            const Int<2> factor(point_index == 2 ? 2 : -2);
            // As the library has it: sums of coordinates, which take 35 bits.
            const auto   sum_x = int64_t(start1.x()) + int64_t(start2.x()), sum_y = int64_t(start1.y()) + int64_t(start2.y());
            if (want_y) {
                const auto a1 = b[0] * factor;
                const auto a2 = a[0] * a[0] * Int<35>(sum_y) - a[0] * b[0] * Int<35>(sum_x - int64_t(point.x()) * 2) + b[0] * b[0] * Int<35>(int64_t(point.y()) * 2);
                circle.y(sum(Term(a1, product), Term(a2, one)).d() / denom);
            }
            if (want_x || want_lower) {
                const auto a1 = a[0] * factor;
                const auto a2 = b[0] * b[0] * Int<35>(sum_x) - a[0] * b[0] * Int<35>(sum_y - int64_t(point.y()) * 2) + a[0] * a[0] * Int<35>(int64_t(point.x()) * 2);
                if (want_x)
                    circle.x(sum(Term(a1, product), Term(a2, one)).d() / denom);
                if (want_lower) {
                    const auto a3 = c.negative() ? negated(c) : c;
                    circle.lower_x(sum(Term(a1, product), Term(a2, one), Term(a3, length), product).d() / denom);
                }
            }
            return;
        }
        const auto c1 = b[0] * Coordinate(end1.x()) - a[0] * Coordinate(end1.y());
        const auto c2 = a[1] * Coordinate(end2.y()) - b[1] * Coordinate(end2.x());
        const auto ix = a[0] * c2 + a[1] * c1;
        const auto iy = b[0] * c2 + b[1] * c1;
        const auto dx = ix - orientation * Coordinate(point.x());
        const auto dy = iy - orientation * Coordinate(point.y());
        if (dx.zero() && dy.zero()) {
            const double denom = to_double(orientation);
            const double x     = to_double(ix) / denom;
            const double y     = to_double(iy) / denom;
            circle             = Circle(x, y, x);
            return;
        }
        const Int<1> sign((point_index == 2 ? 1 : -1) * (orientation.negative() ? 1 : -1));
        const Under  b1(a[0] * a[0] + b[0] * b[0]), b2(a[1] * a[1] + b[1] * b[1]);
        const auto   b3 = a[0] * a[1] + b[0] * b[1];
        const Under  b4(negated(twice((a[0] * dy - b[0] * dx) * (a[1] * dy - b[1] * dx))));
        const Under  b12(b1.value * b2.value);
        // sqrt(sqrt(b1 b2) + b3), which every coordinate needs
        const Int<1>             unit(1);
        const WideExponentDouble inner = sum(Term(unit, b12), Term(b3, one)).sqrt();
        const auto               b34   = b3 * b4.value;
        const auto               dot_1 = dx * a[0] + dy * b[0], dot_2 = dx * a[1] + dy * b[1];
        const auto               square = dx * dx + dy * dy;

        // a1 sqrt(b1) + a2 sqrt(b2) + a3 sqrt(b4 (sqrt(b1 b2) + b3))
        const auto total = [&](const auto &a1, const auto &a2, const auto &a3) {
            const Term               t1(a1, b1), t2(a2, b2);
            const WideExponentDouble left = sum(t1, t2), right = wide(a3) * b4.root * inner;
            if (same_sign(left, right))
                return left + right;
            const auto a33   = a3 * a3;
            const auto rest  = t1.square() + t2.square() - a33 * b34;
            const auto mixed = twice(a1 * a2) - a33 * b4.value;
            return sum(Term(rest, one), Term(mixed, b12)) / (left - right);
        };
        const double temp  = total(negated(dot_2), negated(dot_1), sign).d();
        const double denom = temp * to_double(orientation);
        if (want_y)
            circle.y(total(b[1] * square - iy * dot_2, b[0] * square - iy * dot_1, iy * sign).d() / denom);
        if (want_x || want_lower) {
            const auto a1 = a[1] * square - ix * dot_2, a2 = a[0] * square - ix * dot_1;
            const auto a3 = ix * sign;
            if (want_x)
                circle.x(total(a1, a2, a3).d() / denom);
            if (want_lower) {
                const auto               positive = orientation * square;
                const auto               a4       = temp < 0. ? negated(positive) : positive;
                const Term               t1(a1, b1), t2(a2, b2);
                const Term               t4(a4, one);
                const WideExponentDouble left = sum(t1, t2, t4, b12), right = wide(a3) * b4.root * inner;
                if (same_sign(left, right)) {
                    circle.lower_x((left + right).d() / denom);
                } else {
                    const auto               a33 = a3 * a3;
                    const auto               e1  = twice(a4 * a1), e2 = twice(a4 * a2);
                    const auto               e3  = t1.square() + t2.square() + t4.square() - a33 * b34;
                    const auto               e4  = twice(a1 * a2) - a33 * b4.value;
                    const Term               u1(e1, b1), u2(e2, b2);
                    const Term               u3(e3, one);
                    const Term               u4(e4, b12);
                    const WideExponentDouble first = sum(u1, u2), second = sum(u3, u4);
                    WideExponentDouble       numer = first + second;
                    if (!same_sign(first, second)) {
                        const auto rest  = u1.square() + u2.square() - u3.square() - u4.square();
                        const auto mixed = twice(e1 * e2 - e3 * e4);
                        numer            = sum(Term(rest, one), Term(mixed, b12)) / (first - second);
                    }
                    circle.lower_x((numer / (left - right)).d() / denom);
                }
            }
        }
    }
};

} // namespace Slic3r::Geometry::VoronoiCTypes

// Makes the builder use them. To be included wherever a builder with these traits is.
namespace boost::polygon::detail {

template<>
template<>
class voronoi_predicates<Slic3r::Geometry::VoronoiCTypes::Traits>::mp_circle_formation_functor<site_event<int32>, circle_event<double>>
{
public:
    using site_type   = site_event<int32>;
    using circle_type = circle_event<double>;

    void ppp(const site_type &site1, const site_type &site2, const site_type &site3, circle_type &circle, bool c_x = true, bool c_y = true, bool lower_x = true)
    {
        m_rare.ppp(site1, site2, site3, circle, c_x, c_y, lower_x);
    }
    void pps(const site_type &site1, const site_type &site2, const site_type &site3, int segment_index, circle_type &circle, bool c_x = true, bool c_y = true, bool lower_x = true)
    {
        m_rare.pps(site1, site2, site3, segment_index, circle, c_x, c_y, lower_x);
    }
    void pss(const site_type &site1, const site_type &site2, const site_type &site3, int point_index, circle_type &circle, bool c_x = true, bool c_y = true, bool lower_x = true)
    {
        Slic3r::Geometry::VoronoiCTypes::ExactCircles<site_type, circle_type>::point_and_segments(site1, site2, site3, point_index, circle, c_x, c_y, lower_x);
    }
    void sss(const site_type &site1, const site_type &site2, const site_type &site3, circle_type &circle, bool c_x = true, bool c_y = true, bool lower_x = true)
    {
        Slic3r::Geometry::VoronoiCTypes::ExactCircles<site_type, circle_type>::three_segments(site1, site2, site3, circle, c_x, c_y, lower_x);
    }

private:
    // Circles through two points or more are a small part.
    voronoi_predicates<Slic3r::Geometry::VoronoiCTypes::LibraryTraits>::mp_circle_formation_functor<site_type, circle_type> m_rare;
};

} // namespace boost::polygon::detail

#endif // slic3r_Geometry_VoronoiCircles_hpp_
