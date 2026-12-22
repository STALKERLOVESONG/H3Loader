# H3Loader native build: libmain.so (Unity NativeLoader proxy) + libfusion.so (bootstrap).
# Fork of FusionCore (GPL-3.0). Build with scripts/build-loader.ps1.
cmake_minimum_required(VERSION 3.22.1)
project(H3Loader CXX)

# No debug info, no unneeded symbols and no folder names of the PC it was built on.
add_compile_options(-g0 "-ffile-prefix-map=${CMAKE_SOURCE_DIR}=." "-ffile-prefix-map=${CMAKE_BINARY_DIR}=build")
add_link_options(-s)

add_subdirectory(main)
add_subdirectory(fusion)
