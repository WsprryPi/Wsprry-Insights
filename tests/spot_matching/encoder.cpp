// Cross-check both source encoders at the payload and channel-symbol boundaries.
#include "encoding/wspr.hpp"
#include "wspr_ref_encoder.hpp"
#include <array>
#include <cstdio>
#include <stdexcept>
#include <string>

using namespace wsprrypico::encoding;

std::uint64_t compare(const std::string &call, const char *grid, unsigned power) {
    auto pico = wspr_plan(call, grid, power);
    if (!pico || pico->count != 1)
        throw std::runtime_error(call);
    std::array<unsigned char, 162> symbols{};
    wspr::WsprRefEncoder encoder;
    const auto bits = encoder.encode_with_payload(call.c_str(), grid, power, symbols.data());
    if (bits != pico->frames[0].payload || symbols != pico->frames[0].symbols)
        throw std::runtime_error(call + " payload or symbols differ");
    std::printf("%s %s %u %013llx\n", call.c_str(), grid, power, static_cast<unsigned long long>(bits));
    return bits;
}

int main(int argc, char **argv) {
    if (argc == 2) {
        std::printf("%u\n", unsigned(wspr_hash(argv[1])));
        return 0;
    }
    // The native Pi also permits an explicit extended Type 3 callsign.
    std::array<unsigned char, 162> extended_symbols{};
    wspr::WsprRefEncoder extended_encoder;
    if (extended_encoder.encode_with_payload("<LONGCALL>", "EM18IG", 37, extended_symbols.data()) != 0x2540b8d2e299aULL)
        throw std::runtime_error("native extended Type 3 fixture changed");
    if (compare("<AA0NT>", "EM18IG", 37) != 0x2540b8d25709aULL ||
        compare("<K0KLJ>", "EM18IG", 37) != 0x2540b8d25709aULL ||
        compare("<K0KLJ>", "EM18IH", 37) != 0x2540b93e5709aULL)
        throw std::runtime_error("Type 3 collision fixture changed");
    for (auto power : {0, 3, 7, 10, 13, 17, 20, 23, 27, 30, 33, 37, 40, 43, 47, 50, 53, 57, 60}) {
        for (auto call : {"AA0NT", "F/AA0NT", "DL/AA0NT", "PJ4/AA0NT", "W1A/AA0NT"})
            compare(call, "EM18", power);
        for (unsigned i = 0; i < 10; ++i) {
            compare("AA0NT/" + std::string(1, 'Q' + i), "EM18", power);
            compare("AA0NT/0" + std::to_string(i), "EM18", power);
        }
        for (auto call : {"<AA0NT>", "<K0KLJ>", "<PJ4/AA0NT>"})
            compare(call, "EM18IG", power);
    }
}
